"""Redaction of personal data in tool results.

Snowflake's masking policies (db/snowflake_readonly.sql) are the lock: the agent's role only ever reads
[NAME], [EMAIL] and [PHONE]. This filter is the second layer, for emails and phones whatever column or
expression they arrive in. Names have no shape to match, so they rely on the policy alone.
"""

import re

from agent.utils.json_values import Json, map_strings

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<![\w.-])\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?![\w.-])")
PLACEHOLDER = re.compile(r"\[(?:NAME|EMAIL|PHONE)\]")


def redact_text(text: str) -> str:
    return PHONE.sub("[PHONE]", EMAIL.sub("[EMAIL]", text))


def redact(value: Json) -> Json:
    return map_strings(value, redact_text)


def count_masked(value: Json) -> Json:
    """Add to each query result's first line how many personal values its rows hold masked."""
    return map_strings(value, _with_masked_count)


def _with_masked_count(text: str) -> str:
    head, _, rows = text.partition("\n")
    masked = len(PLACEHOLDER.findall(rows))
    if not head.startswith("Query ") or not masked:
        return text
    return f"{head}, {masked} personal values masked\n{rows}"
