"""A trace of each answer: every model call and tool run, when it started, how long it took, what it cost.

Saved as <traces_dir>/<id>.json and served at /traces/<id>, so a wrong answer can be followed step by
step to the first one that went wrong.
"""

import time
import uuid
from html import escape
from pathlib import Path
from typing import Literal

from claude_agent_sdk import (
    AssistantMessage,
    Message,
    SystemMessage,
    ToolResultBlock,
    ToolUseBlock,
)
from pydantic import BaseModel, Field

from agent.context import shared
from agent.utils.messages import TokenUsage, from_subagent, tool_results, tool_uses

REPLY_TOOL = "StructuredOutput"
DETAIL_LIMIT = 600


class Span(BaseModel):
    kind: Literal["setup", "model", "tool"]
    name: str
    by: str
    start_s: float
    duration_s: float = 0.0
    detail: str = ""
    ok: bool = True


class Trace(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    question: str
    spans: list[Span] = Field(default_factory=list)
    total_s: float = 0.0
    cost_usd: float = 0.0


class TraceRecorder:
    """Time each message as it arrives.

    A model call runs from the last tool result (or the start) until its last message arrives; one call
    can arrive as several messages sharing a message_id. A tool runs from its call to its result.
    """

    def __init__(self, question: str, traces_dir: Path):
        self.trace: Trace = Trace(question=question)
        self._traces_dir: Path = traces_dir
        self._t0: float = time.monotonic()
        self._model_started: float = self._t0
        self._models: dict[str | None, Span] = {}
        self._tools: dict[str, Span] = {}

    def add(self, message: Message) -> None:
        now = time.monotonic()
        by = "report writer" if from_subagent(message) else "analyst"
        if isinstance(message, SystemMessage) and message.subtype == "init":
            _ = self._span("setup", "start the agent", by, self._t0)
            self._model_started = now
        elif isinstance(message, AssistantMessage):
            self._model_answered(message, by, now)
            self._tools_called(tool_uses(message), by, now)
        elif results := tool_results(message):
            self._tools_returned(results, now)
            self._model_started = now

    def finish(self, cost_usd: float) -> str:
        """Save the trace and return where it is served."""
        self.trace.total_s = self._seconds_since(self._t0)
        self.trace.cost_usd = cost_usd
        self._traces_dir.mkdir(exist_ok=True)
        path = self._traces_dir / f"{self.trace.id}.json"
        _ = path.write_text(self.trace.model_dump_json(indent=1))
        return f"/traces/{self.trace.id}"

    def _model_answered(self, message: AssistantMessage, by: str, now: float) -> None:
        span = self._models.get(message.message_id)
        if span is None:
            span = self._span("model", message.model, by, self._model_started)
            self._models[message.message_id] = span
        self._end(span, now)
        tokens = TokenUsage.model_validate(message.usage or {})
        span.detail = f"{tokens.sent:,} tokens in ({tokens.cache_read_input_tokens:,} cached) · {tokens.output_tokens:,} out"

    def _tools_called(self, calls: list[ToolUseBlock], by: str, now: float) -> None:
        for call in calls:
            if call.name != REPLY_TOOL:
                span = self._span("tool", call.name.split("__")[-1], by, now)
                span.detail = str(
                    call.input.get("sql") or call.input.get("prompt") or call.input
                )[:DETAIL_LIMIT]
                self._tools[call.id] = span

    def _tools_returned(self, results: list[ToolResultBlock], now: float) -> None:
        for result in results:
            if span := self._tools.pop(result.tool_use_id, None):
                self._end(span, now)
                span.ok = not result.is_error

    def _span(
        self, kind: Literal["setup", "model", "tool"], name: str, by: str, start: float
    ) -> Span:
        span = Span(kind=kind, name=name, by=by, start_s=round(start - self._t0, 3))
        span.duration_s = self._seconds_since(start)
        self.trace.spans.append(span)
        return span

    def _end(self, span: Span, now: float) -> None:
        span.duration_s = round(now - self._t0 - span.start_s, 3)

    @staticmethod
    def _seconds_since(start: float) -> float:
        return round(time.monotonic() - start, 3)


def page(trace_id: str, traces_dir: Path | None = None) -> str | None:
    """The trace as a page, one row per step with a bar for when it ran; None when there is no such trace."""
    folder = traces_dir or shared().settings.traces_dir
    try:
        trace = Trace.model_validate_json(
            (folder / f"{uuid.UUID(trace_id)}.json").read_text()
        )
    except (ValueError, FileNotFoundError):
        return None
    rows = "".join(_row(span, trace.total_s or 1) for span in trace.spans)
    return f"""<!doctype html><meta charset="utf-8"><title>Trace</title>
<style>
body {{ font: 14px system-ui, sans-serif; margin: 24px; color: #1c2420; }}
table {{ border-collapse: collapse; width: 100%; }} td, th {{ border-bottom: 1px solid #dde3e0; padding: 6px 8px; vertical-align: top; text-align: left; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }} small {{ color: #7c8782; }}
.bar {{ width: 30%; }} .bar i {{ display: block; height: 10px; border-radius: 3px; }} .model {{ background: #257de0; }} .tool {{ background: #f47230; }}
pre {{ margin: 0; white-space: pre-wrap; font-size: 12px; max-width: 46ch; }} .bad td {{ background: #fbecea; }}
</style>
<h2>{escape(trace.question)}</h2>
<p>{trace.total_s:.1f} s · ${trace.cost_usd:.3f} · {len(trace.spans)} steps</p>
<table><tr><th>Step</th><th>Name</th><th class="num">Start</th><th class="num">Took</th><th>When</th><th>Detail</th></tr>{rows}</table>"""


def _row(span: Span, total_s: float) -> str:
    left = span.start_s / total_s * 100
    width = max(span.duration_s / total_s * 100, 0.5)
    return f"""<tr class="{"" if span.ok else "bad"}">
<td>{escape(span.kind)}</td><td><b>{escape(span.name)}</b><br><small>{escape(span.by)}</small></td>
<td class="num">{span.start_s:.2f} s</td><td class="num">{span.duration_s:.2f} s</td>
<td class="bar"><i class="{span.kind}" style="margin-left:{left:.1f}%;width:{width:.1f}%"></i></td>
<td><pre>{escape(span.detail)}</pre></td></tr>"""
