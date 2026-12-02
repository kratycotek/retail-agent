"""Shape checks on SQL, pure and sync, before it reaches the warehouse.

Best effort by design: the read-only login is the lock, the wrap in warehouse.py
is the parser, and the timeout is the ceiling. This layer only catches, for free
and instantly, what the SQL's shape alone shows.

The rules are blunt on purpose. A false positive costs Claude one retry with a
hint; a rule that parses instead of checks is the one that gets bypassed.
"""

import re

from pydantic import BaseModel

from agent.utils.tools import error_text

READABLE_SCHEMAS = {"GOLD", "CONTROL", "INFORMATION_SCHEMA"}
SELECT = re.compile(r"(?is)^\s*(?:SELECT|WITH)\b")
SCHEMA_READ = re.compile(r"(?i)\b(?:FROM|JOIN)\s+([A-Za-z_][\w$]*)\s*\.")
STAGE_READ = re.compile(r"(?i)\b(?:FROM|JOIN)\s+@[\w($]")


class SqlProblem(BaseModel):
    """Why this SQL may not reach the warehouse."""

    message: str

    @property
    def as_reason(self) -> str:
        """The typed error Claude already gets from run_query itself."""
        return error_text("validation", self.message)


def sql_problem(sql: str) -> SqlProblem | None:
    """Why this SQL may not run, or None when its shape is fine.

    1. It starts with SELECT or WITH. In Snowflake a WITH only prefixes a SELECT, so a CTE query is
       still one SELECT.
    2. It holds no semicolon but a trailing one, which keeps a WITH from hiding a second statement.
    3. Every schema it reads FROM or JOINs is readable. Quoted or spaced names ("MY SCHEMA".T)
       escape the pattern on purpose and fall through to the login's grants, which refuse them.
    4. It reads no stage (@stage).
    """
    text = sql.strip()
    if not SELECT.match(text):
        return SqlProblem(message="run_query runs one SELECT")
    if ";" in text.rstrip(";").rstrip():
        return SqlProblem(message="one SELECT, no semicolons inside it")
    schemas: list[str] = SCHEMA_READ.findall(text)
    for schema in schemas:
        if schema.upper() not in READABLE_SCHEMAS:
            return SqlProblem(message=f"{schema} is not a schema you can read")
    if STAGE_READ.search(text):
        return SqlProblem(message="run_query reads tables, not stages")
    return None
