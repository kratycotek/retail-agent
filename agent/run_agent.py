"""Every question's one way through, for the chat (agent/answer.py) and `just ask` alike.

Claude Agent SDK: https://code.claude.com/docs/en/agent-sdk/quickstart
"""

import asyncio
import sys
from collections.abc import AsyncIterator

from app.contract import Answer, Usage
from claude_agent_sdk import ClaudeSDKClient, ResultMessage

from agent.context import Context, shared
from agent.guard.question import check_question
from agent.utils.options import agent_options
from agent.utils.sessions import NotOwner
from agent.utils.turns import TurnBuilder
from agent.utils.warehouse import QueryError, Warehouse

COMMAND_LINE = "command-line"
NOT_FOUND = "this chat was not found"


async def run_agent(
    question: str, chat_id: str, user: str, context: Context | None = None
) -> AsyncIterator[Answer]:
    """Yield the answer as it grows, one question at a time per chat.

    1. The warehouse's last load and the chat's session: a refused login or another user's chat
       ends here, and a chat begun on an older load starts fresh.
    2. The input guard labels the question while the agent starts; a refusal sends the agent nothing.
    3. The agent answers in the chat's session, and the chat is saved with its cost and facts.
    """
    context = context or shared()
    async with context.sessions.lock(chat_id):
        async for turn in _answer(question, chat_id, user, context):
            yield turn


async def _answer(
    question: str, chat_id: str, user: str, context: Context
) -> AsyncIterator[Answer]:
    try:
        loaded_at = await _last_load(context.warehouse)
        saved, note = context.sessions.lookup(chat_id, user, loaded_at)
    except QueryError as error:
        yield Answer(blocked=str(error))
        return
    except NotOwner:
        yield Answer(blocked=NOT_FOUND)
        return

    builder = TurnBuilder(question, note, saved.spent, context)
    check = asyncio.create_task(check_question(question, context))
    async with ClaudeSDKClient(agent_options(context, saved.session_id)) as claude:
        refusal, cost_usd = await check
        if refusal:
            yield Answer(blocked=refusal, usage=Usage(cost_usd=cost_usd))
            return
        await claude.query(saved.prompt(question))
        async for message in claude.receive_response():
            turn = builder.add(message)
            if isinstance(message, ResultMessage):
                answered = saved.answered(
                    message, question, turn, context.settings.facts_kept
                )
                context.sessions.save(chat_id, answered)
            yield turn


async def _last_load(warehouse: Warehouse) -> str:
    """The warehouse's last load; "unknown" when it can't be read, but a refused login is raised."""
    try:
        return await asyncio.to_thread(warehouse.last_load)
    except QueryError as error:
        if error.kind == "permission":
            raise
        return "unknown"


async def ask_once(question: str) -> None:
    """`just ask`: the command line keeps one chat, so a second run follows on from the first."""
    context = shared()
    last = Answer()
    try:
        async for last in run_agent(question, COMMAND_LINE, COMMAND_LINE, context):
            pass
    finally:
        context.close()
    print(f"Not answered: {last.blocked}." if last.blocked else last.text)
    if last.usage:
        print(f"\n{len(last.steps)} steps · ${last.usage.cost_usd:.3f}")


if __name__ == "__main__":
    asyncio.run(ask_once(" ".join(sys.argv[1:])))
