"""The Answer the chat UI draws, and the pieces it is made of."""

import json
from typing import Literal

from pydantic import BaseModel, Field

OUTPUT_LIMIT = 4000

type Cell = str | int | float | bool | None
type Row = dict[str, Cell]


class Step(BaseModel):
    """One tool call and its result, whoever ran it, or a thought or note Claude wrote on the way."""

    kind: Literal["tool", "thinking", "note"] = "tool"
    tool: str
    input: str = ""
    result: str = ""
    ok: bool = True
    full_input: dict[str, object] = Field(default_factory=dict)
    full_output: str = ""
    by: Literal["claude", "app"] = "claude"
    meta: str = ""
    """Extra facts about the step, such as the tokens and time a subagent used."""
    tool_use_id: str = Field(default="", exclude=True)
    """The SDK's id for the call, to match its result to the step; never sent to the page."""

    def done(self, result: str, output: object = None, ok: bool = True) -> None:
        """Finish the step with a short result and, when given, the full output it produced."""
        self.result, self.ok = result, ok
        if output is not None:
            text = (
                output
                if isinstance(output, str)
                else json.dumps(output, indent=1, default=str)
            )
            self.full_output = (
                text if len(text) <= OUTPUT_LIMIT else text[:OUTPUT_LIMIT] + "\n…"
            )


class ModelUsage(BaseModel):
    """One model's tokens and cost within an answer."""

    model: str
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cost_usd: float = 0.0


class Usage(BaseModel):
    """Tokens, cost and time for one answer, in total and per model."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    thinking_tokens: int = 0
    duration_ms: int = 0
    api_duration_ms: int = 0
    turns: int = 0
    models: list[ModelUsage] = Field(default_factory=list)


class RateLimit(BaseModel):
    """How much of one plan usage window is used."""

    window: str
    used_pct: float | None = None
    resets_at: int | None = None
    status: str = "allowed"


class Marker(BaseModel):
    """A point to call out on the chart, such as "Sales peaked here" or "Today"."""

    x: str | int | float = Field(
        description="The x value it sits at, exactly as in the rows."
    )
    label: str = Field(
        description='A few words, such as "Sales peaked here" or "Today".'
    )
    series: str | None = Field(
        default=None,
        description="The series whose value at x it marks; null draws a line across the whole plot.",
    )


class Chart(BaseModel):
    """A chart drawn from the answer's rows."""

    type: Literal["bar", "line", "pie"]
    x: str = Field(
        description="The column along the x axis, or each slice's name in a pie."
    )
    y: list[str] = Field(
        description="The measure columns, all in the same unit; each is a series. One for a pie, or when `series` splits the rows."
    )
    series: str | None = Field(
        default=None,
        description="A column whose values each become their own line, bar or slice, such as region or year, when the rows have one row per x and series.",
    )
    dotted: list[str] = Field(
        default_factory=list,
        description="Series to draw dotted, such as last year or a target, by y column or `series` value.",
    )
    markers: list[Marker] = Field(default_factory=list, max_length=4)
    partial_last: bool = Field(
        default=False,
        description="The last x isn't complete yet, such as the current month.",
    )
    title: str = Field(
        default="", description="What the chart shows, not what it concludes."
    )


class Answer(BaseModel):
    """Everything the UI can show for one question."""

    text: str = ""
    draft: str = ""
    """The reply as it streams in, word by word; `text` replaces it once the reply is final."""
    usage: Usage | None = None
    steps: list[Step] = Field(default_factory=list)
    sql: str | None = None
    rows: list[Row] | None = None
    blocked: str | None = None
    choices: list[str] = Field(default_factory=list)
    definitions: list[str] = Field(default_factory=list)
    trace_url: str | None = None
    chart: Chart | None = None
    messages: list[dict[str, object]] = Field(default_factory=list)
    followups: list[str] = Field(default_factory=list)
    """Messages sent while the answer was being worked on, which steered it."""
    stopped: bool = False
    thinking_estimate: int = 0
    """Claude's running estimate of the tokens in the thought it is having now; 0 when not thinking."""
    model: str | None = None
    limits: list[RateLimit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
