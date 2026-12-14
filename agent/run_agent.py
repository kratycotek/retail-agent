"""Every question's one way through, for the chat (agent/answer.py) and `just ask` alike.

Messages sent while an answer is being worked on come through here too (steer, stop), so every message
passes the same input guard. Claude Agent SDK: https://code.claude.com/docs/en/agent-sdk/quickstart
"""

import asyncio
import sys
from collections.abc import AsyncIterator

from app.contract import Answer, Usage
from claude_agent_sdk import ClaudeSDKClient, Message, ResultMessage, UserMessage

from agent.context import Context, shared
from agent.guard.question import Refused, check_question
from agent.utils.live import LiveAnswer, TooLate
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
    3. The agent answers in the chat's session; while it works, its owner can steer or stop it.
    4. The finished turn is saved with the chat's session, usage and facts.
    """
    context = context or shared()
    async with context.sessions.lock(chat_id):
        async for turn in _answer(question, chat_id, user, context):
            yield turn


async def steer(
    chat_id: str, user: str, message: str, context: Context | None = None
) -> None:
    """Send a message into the chat's running answer, once the input guard has let it through."""
    context = context or shared()
    live = context.live.owned(chat_id, user)
    if not live.taking_follow_ups:
        raise TooLate(chat_id)
    refusal, _ = await check_question(message, context)
    if refusal:
        raise Refused(refusal)
    await live.steer(message)


async def stop(chat_id: str, user: str, context: Context | None = None) -> None:
    await (context or shared()).live.owned(chat_id, user).stop()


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

    builder = TurnBuilder(question, note, saved.used, context)
    check = asyncio.create_task(check_question(question, context))
    result: ResultMessage | None = None
    async with ClaudeSDKClient(agent_options(context, saved.session_id)) as claude:
        refusal, cost_usd = await check
        if refusal:
            yield Answer(blocked=refusal, usage=Usage(cost_usd=cost_usd))
            return
        with context.live.running(chat_id, user, claude, builder.turn) as live:
            await claude.query(saved.prompt(question))
            async for message in _messages(
                claude, live, context.settings.follow_up_wait_s
            ):
                turn = builder.add(message)
                if isinstance(message, ResultMessage):
                    result = message
                    if live.pending and not turn.stopped:
                        builder.carry_on()
                yield turn

    if builder.turn.stopped:
        builder.finish_stopped()
    if result:
        settings = context.settings
        answered = saved.answered(
            result, question, builder.turn, settings.facts_kept, settings.title_length
        )
        context.chats.record(chat_id, answered, question, builder.turn)
    yield builder.turn


async def _messages(
    claude: ClaudeSDKClient, live: LiveAnswer, follow_up_wait_s: float
) -> AsyncIterator[Message]:
    """The agent's messages for this question, including any turn a late follow-up starts.

    The stream ends at a result, unless a follow-up arrived too late for that turn: then it waits up
    to follow_up_wait_s for the turn that answers it. The CLI echoes each user message as it takes it
    in, which is how a follow-up stops waiting.
    """
    stream = aiter(claude.receive_messages())
    wait: float | None = None
    while True:
        try:
            message = await asyncio.wait_for(anext(stream), wait)
        except (StopAsyncIteration, TimeoutError):
            return
        if isinstance(message, UserMessage) and isinstance(message.content, str):
            live.taken_in(message.content)
        yield message
        if isinstance(message, ResultMessage):
            if live.turn.stopped or not live.pending:
                return
            wait = follow_up_wait_s
        else:
            wait = None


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
