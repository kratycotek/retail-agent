"""Serve the chat page and stream each Answer snapshot to it as server-sent events."""

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from agent.answer import answer
from agent.utils import trace

STATIC = Path(__file__).resolve().parent / "static"
LIVE_RELOAD = os.environ.get("LIVE_RELOAD") == "1"
RELOAD_SCRIPT = '<script>new EventSource("/dev/reload").onmessage = () => location.reload();</script>'


app = FastAPI(title="Retail agent")


class Question(BaseModel):
    question: str
    chat_id: str
    user: str


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    html = (STATIC / "index.html").read_text()
    return html.replace("</body>", f"{RELOAD_SCRIPT}\n</body>") if LIVE_RELOAD else html


@app.post("/api/ask")
async def ask(body: Question) -> StreamingResponse:
    async def events():
        async for snapshot in answer(body.question, body.chat_id, body.user):
            yield f"data: {snapshot.model_dump_json()}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/traces/{trace_id}", response_class=HTMLResponse)
def trace_page(trace_id: str) -> str:
    """One answer's trace: each model call and tool run, when it started and how long it took."""
    if (html := trace.page(trace_id)) is None:
        raise HTTPException(404, "No such trace.")
    return html


if LIVE_RELOAD:
    from watchfiles import awatch

    @app.get("/dev/reload")
    async def reload_events() -> StreamingResponse:
        """Tell open pages to reload whenever a file in app/static changes."""

        async def events():
            async for _ in awatch(STATIC):
                yield "data: reload\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")
