"""The chat's entry point: every question goes through run_agent, like every other caller."""

from collections.abc import AsyncIterator

from app.contract import Answer

from agent.run_agent import run_agent


async def answer(question: str, chat_id: str, user: str) -> AsyncIterator[Answer]:
    """Yield the answer as it grows; the UI redraws on every yield."""
    async for turn in run_agent(question, chat_id, user):
        yield turn
