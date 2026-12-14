"""Serve the chat page, stream each Answer snapshot to it as server-sent events, and serve past chats."""

import os
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from agent.answer import answer
from agent.context import shared
from agent.guard.question import Refused
from agent.run_agent import steer, stop
from agent.utils import trace
from agent.utils.chats import Chat, ChatSummary, NoSuchChat
from agent.utils.live import NotRunning, TooLate
from agent.utils.sessions import NotOwner

STATIC = Path(__file__).resolve().parent / "static"
LIVE_RELOAD = os.environ.get("LIVE_RELOAD") == "1"
RELOAD_SCRIPT = '<script>new EventSource("/dev/reload").onmessage = () => location.reload();</script>'
NO_SUCH_CHAT = HTTPException(404, "No such chat.")
NOT_YOURS = HTTPException(403, "This chat belongs to another user.")
NOTHING_RUNNING = HTTPException(409, "No answer is being worked on in this chat.")

app = FastAPI(title="Retail agent")


class Question(BaseModel):
    question: str
    chat_id: str
    user: str


class Owner(BaseModel):
    user: str


class FollowUp(BaseModel):
    user: str
    message: str


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    html = (STATIC / "index.html").read_text()
    return html.replace("</body>", f"{RELOAD_SCRIPT}\n</body>") if LIVE_RELOAD else html


@app.post("/api/ask")
async def ask(body: Question) -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        async for snapshot in answer(body.question, body.chat_id, body.user):
            yield f"data: {snapshot.model_dump_json()}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/api/chats")
def chats(user: str) -> list[ChatSummary]:
    """The user's past chats, most recent first."""
    return shared().chats.of_user(user)


@app.get("/api/chats/{chat_id}")
def chat(chat_id: str, user: str) -> Chat:
    """One past chat with its turns, to draw it again and carry on."""
    try:
        return shared().chats.open(chat_id, user)
    except NoSuchChat:
        raise NO_SUCH_CHAT from None
    except NotOwner:
        raise NOT_YOURS from None


@app.post("/api/chats/{chat_id}/fork")
async def fork(chat_id: str, body: Owner) -> ChatSummary:
    """Copy a chat into a new one that carries on separately."""
    try:
        return await shared().chats.fork(chat_id, body.user)
    except NoSuchChat:
        raise NO_SUCH_CHAT from None
    except NotOwner:
        raise NOT_YOURS from None


@app.post("/api/chats/{chat_id}/follow-up", status_code=202)
async def follow_up(chat_id: str, body: FollowUp) -> dict[str, str]:
    """Steer the answer being worked on: 409 when it's too late and the message should be asked next,
    422 when the input guard refuses it."""
    try:
        await steer(chat_id, body.user, body.message)
    except NotRunning:
        raise NOTHING_RUNNING from None
    except TooLate:
        raise HTTPException(409, "The answer is already being written.") from None
    except Refused as refused:
        raise HTTPException(422, str(refused)) from None
    except NotOwner:
        raise NOT_YOURS from None
    return {}


@app.post("/api/chats/{chat_id}/stop", status_code=202)
async def stop_answer(chat_id: str, body: Owner) -> dict[str, str]:
    """Interrupt the answer being worked on; its stream ends with what it had so far."""
    try:
        await stop(chat_id, body.user)
    except NotRunning:
        raise NOTHING_RUNNING from None
    except NotOwner:
        raise NOT_YOURS from None
    return {}


@app.get("/traces/{trace_id}", response_class=HTMLResponse)
def trace_page(trace_id: str) -> str:
    """One answer's trace: each model call and tool run, when it started and how long it took."""
    if (html := trace.page(trace_id)) is None:
        raise HTTPException(404, "No such trace.")
    return html


if LIVE_RELOAD:
    from watchfiles import awatch  # pyright: ignore[reportUnknownVariableType]

    @app.get("/dev/reload")
    async def reload_events() -> StreamingResponse:
        """Tell open pages to reload whenever a file in app/static changes."""

        async def events() -> AsyncIterator[str]:
            async for _ in awatch(STATIC):
                yield "data: reload\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")
