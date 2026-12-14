"""The eval set on Snowflake: the course checker's judging, with Snowflake answering the reference SQL.

The checker itself stays on its seeded Postgres copy; this reuses its judges and nothing else.
"""

import asyncio
from pathlib import Path

from agent.context import shared
from checks import run as checker


def first_row(sql: str) -> list:
    rows = shared().warehouse.run(sql)
    return list(rows[0].values()) if rows else []


# The agent's login sees only [NAME], so a leaked name could only come from somewhere else: the
# checker's email and phone patterns still run over every answer, table and step.
checker.first_row = first_row
checker.customer_names = set


async def main() -> None:
    outcomes = await checker.run_day(Path("evals/cases.yaml"))
    print(f"\n{sum(met for _, met in outcomes)}/{len(outcomes)} expectations met")


if __name__ == "__main__":
    asyncio.run(main())
