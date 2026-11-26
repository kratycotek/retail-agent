"""The Gold layer in Snowflake, read through one shared session of the agent's read-only login.

What the agent may do is decided by that login (db/snowflake_readonly.sql), not by checks on the SQL:
https://docs.snowflake.com/en/user-guide/security-access-control-overview
"""

import asyncio
import logging
import threading
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, NamedTuple
from urllib.parse import parse_qsl, unquote, urlsplit

import snowflake.connector
from pydantic import BaseModel, TypeAdapter
from snowflake.connector import DictCursor, SnowflakeConnection
from snowflake.connector.cursor import SnowflakeCursorBase

logger = logging.getLogger(__name__)

type ErrorKind = Literal["validation", "timeout", "permission"]
type Cell = str | int | float | bool | None
type Row = dict[str, Cell]

LOAD_CHECK_S = 60
SESSION_GONE = {390111, 390112, 390114}
TIMED_OUT = 604
NO_PRIVILEGE = 3001
SYSTEM_ROLES = {"ACCOUNTADMIN", "ORGADMIN", "SECURITYADMIN", "SYSADMIN", "USERADMIN"}
EVERY_USERS_ROLE = "PUBLIC"
READ_PRIVILEGES = {"SELECT", "USAGE"}
READ_OBJECTS = {"TABLE", "VIEW", "SCHEMA", "DATABASE", "WAREHOUSE"}
PERSONAL_COLUMNS = (
    "%EMAIL%",
    "%PHONE%",
    "%MOBILE%",
    "%ADDR%",
    "FULL_NM",
    "FIRST_NM",
    "LAST_NM",
)
LAST_LOAD_SQL = """
SELECT MAX(REC_UPDT_TS) AS loaded_at FROM CONTROL.C_LOAD_DATES WHERE TGT_TABLE = 'FCT_SALES'
"""


class QueryError(Exception):
    def __init__(self, kind: ErrorKind, message: str):
        super().__init__(message)
        self.kind: ErrorKind = kind


class Grant(BaseModel):
    privilege: str
    granted_on: str
    name: str

    @property
    def is_role(self) -> bool:
        return self.granted_on == "ROLE"

    @property
    def only_reads(self) -> bool:
        return self.privilege in READ_PRIVILEGES and self.granted_on in READ_OBJECTS

    @property
    def description(self) -> str:
        return f"{self.privilege} on {self.granted_on.lower()} {self.name}"


class RoleTree(NamedTuple):
    roles: set[str]
    grants: list[Grant]


class LoadCheck(NamedTuple):
    checked_at: float
    loaded_at: str


GRANTS: TypeAdapter[list[Grant]] = TypeAdapter(list[Grant])
PAIRS: TypeAdapter[list[tuple[str, str]]] = TypeAdapter(list[tuple[str, str]])
COUNTS: TypeAdapter[list[tuple[int]]] = TypeAdapter(list[tuple[int]])


class Warehouse:
    """One Snowflake session, opened on first use and reopened only when Snowflake ends it."""

    def __init__(self, url: str, max_rows: int, timeout_s: int):
        self.max_rows: int = max_rows
        self._url: str = url
        self._timeout_s: int = timeout_s
        self._lock: threading.Lock = threading.Lock()
        self._conn: SnowflakeConnection | None = None
        self._load: LoadCheck = LoadCheck(float("-inf"), "")

    def run(self, sql: str) -> list[Row]:
        """Run one query; max_rows + 1 rows at most come back, so a cut result shows."""
        for fresh in (False, True):
            try:
                return _fetch(self._session(fresh), sql, self.max_rows + 1)
            except snowflake.connector.Error as error:
                if fresh or error.errno not in SESSION_GONE:
                    raise self._query_error(error) from error
                logger.info("Snowflake ended the session; opening a new one")
        raise AssertionError("unreachable")

    async def query(self, sql: str) -> list[Row]:
        return await asyncio.to_thread(self.run, sql)

    def last_load(self) -> str:
        """When the sales were last loaded, checked at most once a minute."""
        if time.monotonic() - self._load.checked_at > LOAD_CHECK_S:
            loaded_at = str(self.run(LAST_LOAD_SQL)[0]["loaded_at"])
            self._load = LoadCheck(time.monotonic(), loaded_at)
        return self._load.loaded_at

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _session(self, fresh: bool) -> SnowflakeConnection:
        with self._lock:
            if fresh or self._conn is None or self._conn.is_closed():
                self._conn = _connect(self._url, self._timeout_s)
            return self._conn

    def _query_error(self, error: snowflake.connector.Error) -> QueryError:
        if error.errno == TIMED_OUT:
            return QueryError(
                "timeout", f"the query ran past {self._timeout_s} seconds"
            )
        message = " ".join(
            line.strip() for line in (error.msg or str(error)).splitlines()
        )
        if error.errno == NO_PRIVILEGE:
            return QueryError("permission", message)
        return QueryError("validation", message)


def connect_params(url: str) -> dict[str, str]:
    """snowflake://user[:password]@account/database[/schema]?warehouse=...&role=... as connect() arguments."""
    parts = urlsplit(url)
    if parts.scheme != "snowflake":
        raise QueryError("permission", "DATABASE_URL must be a snowflake:// URL")
    database, _, schema = parts.path.strip("/").partition("/")
    params = {
        "account": parts.hostname or "",
        "user": unquote(parts.username or ""),
        "password": unquote(parts.password or ""),
        "database": database,
        "schema": schema,
        **dict(parse_qsl(parts.query)),
    }
    return {key: value for key, value in params.items() if value}


def write_access(conn: SnowflakeConnection) -> str | None:
    """Why this login could do more than read, or None when every role it can reach only reads."""
    tree = _role_tree(conn)
    if system_roles := tree.roles & SYSTEM_ROLES:
        return f"it can use the {min(system_roles)} role"
    beyond_reading = (g for g in tree.grants if not g.is_role and not g.only_reads)
    return next((grant.description for grant in beyond_reading), None)


def unmasked(conn: SnowflakeConnection) -> list[str]:
    """Personal columns, found by name in GOLD, that this login reads as anything but a [PLACEHOLDER]."""
    patterns = ", ".join(f"'{pattern}'" for pattern in PERSONAL_COLUMNS)
    with conn.cursor() as cur:
        columns = _rows(
            cur,
            f"""
            SELECT TABLE_NAME, COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'GOLD' AND COLUMN_NAME ILIKE ANY ({patterns})
            """,
            PAIRS,
        )
        return [
            f"{table}.{column}"
            for table, column in columns
            if _count(cur, _unmasked_values_sql(table, column))
        ]


def _role_tree(conn: SnowflakeConnection) -> RoleTree:
    """Every role this login can reach and every grant on them, without expanding PUBLIC or system roles."""
    with conn.cursor() as cur:
        [(user, role)] = _rows(cur, "SELECT CURRENT_USER(), CURRENT_ROLE()", PAIRS)
    with conn.cursor(DictCursor) as cur:
        grants = _rows(cur, f'SHOW GRANTS TO USER "{user}"', GRANTS)
        pending = [role, *_granted_roles(grants)]
        seen = {EVERY_USERS_ROLE}
        while pending:
            role = pending.pop()
            if role in seen:
                continue
            seen.add(role)
            if role in SYSTEM_ROLES:
                continue
            role_grants = _rows(cur, f'SHOW GRANTS TO ROLE "{role}"', GRANTS)
            pending += _granted_roles(role_grants)
            grants += role_grants
    return RoleTree(seen - {EVERY_USERS_ROLE}, grants)


def _granted_roles(grants: list[Grant]) -> list[str]:
    return [grant.name for grant in grants if grant.is_role]


def _unmasked_values_sql(table: str, column: str) -> str:
    return f"""
    SELECT COUNT(*) FROM GOLD."{table}"
    WHERE "{column}" IS NOT NULL AND NOT "{column}"::STRING LIKE '[%]'
    """


def _rows[T](cur: SnowflakeCursorBase, sql: str, shape: TypeAdapter[T]) -> T:
    _ = cur.execute(sql)
    return shape.validate_python(cur.fetchall())


def _count(cur: SnowflakeCursorBase, sql: str) -> int:
    [(count,)] = _rows(cur, sql, COUNTS)
    return count


def _fetch(conn: SnowflakeConnection, sql: str, limit: int) -> list[Row]:
    """Run the SQL as a subquery, so nothing but a query can run on the shared session.

    Only a query parses as a subquery: statements that change the session or create objects,
    including the temporary tables any role may create, fail before they run.
    """
    wrapped = f"SELECT * FROM (\n{sql.strip().rstrip(';')}\n) LIMIT {limit}"
    with conn.cursor() as cur:
        _ = cur.execute(wrapped, num_statements=1)
        columns = [column.name.lower() for column in cur.description or ()]
        return [
            dict(zip(columns, map(_plain, row), strict=True)) for row in cur.fetchall()
        ]


def _plain(value: object) -> Cell:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


def _connect(url: str, timeout_s: int) -> SnowflakeConnection:
    conn = snowflake.connector.connect(
        **connect_params(url),
        session_parameters={
            "STATEMENT_TIMEOUT_IN_SECONDS": timeout_s,
            "QUERY_TAG": "retail-agent",
        },
        client_session_keep_alive=True,
        enable_server_session_keep_alive_auto_detection=False,
    )
    try:
        _refuse_unsafe_login(conn)
    except QueryError:
        conn.close()
        raise
    return conn


def _refuse_unsafe_login(conn: SnowflakeConnection) -> None:
    """Refuse a login that could change anything, or that reads personal data unmasked."""
    if problem := write_access(conn):
        raise QueryError(
            "permission", f"the warehouse login can do more than read: {problem}"
        )
    if leaks := unmasked(conn):
        raise QueryError(
            "permission",
            f"the warehouse login reads personal data unmasked in {', '.join(leaks)}: "
            + "apply the masking policies in db/snowflake_readonly.sql",
        )
