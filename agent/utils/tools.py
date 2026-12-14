"""run_query, the agent's one tool, served in-process over MCP, and the text of its results.

Tools only return results; the answer is built from the message stream (turns.py).
https://code.claude.com/docs/en/agent-sdk/custom-tools
"""

import hashlib
import json
from typing import Annotated, NamedTuple

from app.contract import Row
from claude_agent_sdk import (
    McpSdkServerConfig,
    ToolAnnotations,
    create_sdk_mcp_server,
    tool,
)
from pydantic import BaseModel, TypeAdapter

from agent.utils.json_values import Json
from agent.utils.warehouse import ErrorKind, QueryError, Warehouse

SERVER = "warehouse"
RUN_QUERY = f"mcp__{SERVER}__run_query"
HINTS: dict[ErrorKind, str] = {
    "validation": "INFORMATION_SCHEMA.COLUMNS lists the tables and columns you can read.",
    "timeout": "Aggregate more in SQL or narrow the period; don't run the same query again.",
    "permission": "Only a single SELECT on the tables you can read may run.",
}
ROWS: TypeAdapter[list[Row]] = TypeAdapter(list[Row])


class RunQueryArgs(BaseModel):
    sql: str


class QueryResult(NamedTuple):
    sql: str
    rows: list[Row]


def query_id(sql: str) -> str:
    """A short id taken from the SQL, so the reply can name the query its answer rests on."""
    return hashlib.sha1(sql.strip().encode()).hexdigest()[:6]


def error_text(kind: ErrorKind, message: str) -> str:
    return f"Error ({kind}): {message}\nHint: {HINTS[kind]}"


def result_text(sql: str, rows: list[Row], max_rows: int) -> str:
    """'Query <id>: <n> rows' on the first line, then the rows as JSON, at most max_rows of them."""
    cut = ", cut off at the row cap" if len(rows) > max_rows else ""
    shown = rows[:max_rows]
    return f"Query {query_id(sql)}: {len(shown)} rows{cut}\n{json.dumps(shown)}"


def parse_result(sql: str, text: str) -> QueryResult:
    return QueryResult(sql, ROWS.validate_json(text.partition("\n")[2] or "[]"))


def warehouse_server(warehouse: Warehouse) -> McpSdkServerConfig:
    @tool(
        "run_query",
        f"Run one Snowflake SELECT and get at most {warehouse.max_rows} rows back as JSON. Use it for every number in your answer and to look up tables, columns and spellings.",
        {
            "sql": Annotated[
                str,
                "One SELECT, naming tables with their schema, such as GOLD.FCT_SALES",
            ]
        },
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    async def run_query(args: dict[str, Json]) -> dict[str, Json]:
        sql = RunQueryArgs.model_validate(args).sql
        try:
            rows = await warehouse.query(sql)
        except QueryError as error:
            return _text_content(error_text(error.kind, str(error)), is_error=True)
        return _text_content(result_text(sql, rows, warehouse.max_rows))

    return create_sdk_mcp_server(SERVER, tools=[run_query])


def _text_content(text: str, is_error: bool = False) -> dict[str, Json]:
    return {"content": [{"type": "text", "text": text}], "is_error": is_error}
