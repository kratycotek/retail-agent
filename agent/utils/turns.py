"""Build the Answer the chat draws from the SDK's message stream; tools never touch it."""

from typing import ClassVar

from app.contract import Answer, Chart, Usage
from claude_agent_sdk import (
    Message,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    ToolResultBlock,
)
from pydantic import BaseModel, ConfigDict, Field, JsonValue, create_model
from pydantic.config import JsonDict

from agent.context import Context
from agent.utils.charts import fit_chart, in_drawing_order
from agent.utils.draft import DraftStream
from agent.utils.insights import record_insights, usage
from agent.utils.json_values import JSON_OBJECT, Json
from agent.utils.messages import (
    from_subagent,
    result_text,
    structured_output,
    tool_results,
    tool_uses,
)
from agent.utils.steps import record_steps
from agent.utils.tools import (
    RUN_QUERY,
    QueryResult,
    RunQueryArgs,
    parse_result,
    query_id,
)
from agent.utils.trace import TraceRecorder

STOPPED = {
    "error_max_turns": "it took more steps than one answer may",
    "error_max_budget_usd": "it reached the spending limit for one answer",
}
STOPPED_EARLY = "Stopped before the agent wrote an answer."
THINKING = "thinking_tokens"


class Reply(BaseModel):
    """The agent's final reply, enforced by output_format."""

    model_config: ClassVar[ConfigDict] = ConfigDict(use_attribute_docstrings=True)

    answer: str
    """Plain sentences for the manager; the rows show separately as a table."""
    query: str | None
    """The id of the run_query result your answer rests on (from its first line, 'Query <id>: ...'); its rows show under the answer. Null when no query backs the answer."""
    chart: Chart | None
    """A chart of the rows `query` names, when they compare several values; null for a single figure. Its columns, series and marker x values come from those rows."""
    metrics: list[str]
    """The metrics from the metric definitions your answer uses, such as Net Sales or ABV; their definitions show under the answer. Empty when it uses none."""
    refused: str | None
    """When you don't answer because the question isn't about the sales data or asks for personal details: why, as words that follow 'Refused because', such as 'it asks for customers' contact details'. Null otherwise, also when the data can't answer it."""
    handoff: str | None
    """When the question goes to the analytics team instead (see the rules): one line telling them what the manager needs. Null otherwise."""
    choices: list[str] = Field(max_length=3)
    """Only when the question could mean different things: 2 or 3 complete questions, each naming a metric and a period, for the manager to pick from; they show as buttons, so an answer that asks the manager to pick always fills these. Empty otherwise."""

    @classmethod
    def plain(cls, text: str) -> "Reply":
        return cls(
            answer=text,
            query=None,
            chart=None,
            metrics=[],
            refused=None,
            handoff=None,
            choices=[],
        )


class ThinkingProgress(BaseModel):
    estimated_tokens: int = 0


def reply_schema(metric_names: list[str]) -> dict[str, Json]:
    """The reply's JSON schema, with `metrics` limited to the metrics docs/metrics.md defines."""

    def only_known_metrics(schema: JsonDict) -> None:
        schema["items"] = {"type": "string", "enum": list[JsonValue](metric_names)}

    metrics = Reply.model_fields["metrics"]
    limited = create_model(
        "Reply",
        __base__=Reply,
        metrics=(
            list[str],
            Field(
                description=metrics.description, json_schema_extra=only_known_metrics
            ),
        ),
    )
    return JSON_OBJECT.validate_python(limited.model_json_schema())


class TurnBuilder:
    """Fold each message into the answer: the draft and steps as they happen, then the reply and its query."""

    def __init__(
        self, question: str, note: str | None, before: Usage | None, context: Context
    ):
        self.turn: Answer = Answer()
        self.trace: TraceRecorder = TraceRecorder(question, context.settings.traces_dir)
        self._question: str = question
        self._note: str | None = note
        self._before: Usage | None = before
        self._context: Context = context
        self._draft: DraftStream = DraftStream()
        self._earlier_answers: list[str] = []
        self._sql_by_call: dict[str, str] = {}
        self._results: dict[str, QueryResult] = {}

    def add(self, message: Message) -> Answer:
        if isinstance(message, StreamEvent):
            self._extend_draft(message)
            return self.turn
        if isinstance(message, SystemMessage) and message.subtype == THINKING:
            self.turn.thinking_estimate = ThinkingProgress.model_validate(
                message.data
            ).estimated_tokens
            return self.turn
        self.turn.thinking_estimate = 0
        record_steps(self.turn, message)
        record_insights(self.turn, message)
        self.trace.add(message)
        if from_subagent(message):
            return self.turn
        if isinstance(message, ResultMessage):
            self._finish(message)
        else:
            self._remember_queries(message)
            self._keep_results(tool_results(message))
        return self.turn

    def carry_on(self) -> None:
        """Keep the answer just given, before the agent answers a late follow-up in the same turn."""
        self._earlier_answers, self.turn.text = [self.turn.text], ""

    def finish_stopped(self) -> None:
        """Keep what a stopped answer had written, so the turn still reads as finished."""
        self.turn.text = self.turn.text or self.turn.draft or STOPPED_EARLY
        self.turn.draft = ""
        for step in self.turn.steps:
            if step.kind == "tool" and not step.result:
                step.done("stopped", ok=False)

    def show_query(self, qid: str | None, chart: Chart | None) -> None:
        """The only place the answer's SQL, rows and chart are set: from the run_query result the reply names."""
        if qid not in self._results:
            return
        sql, rows = self._results[qid]
        fitted = fit_chart(chart, rows) if chart else None
        if fitted:
            rows = in_drawing_order(fitted, rows)
        self.turn.sql, self.turn.rows, self.turn.chart = sql, rows, fitted

    def _extend_draft(self, event: StreamEvent) -> None:
        if text := self._draft.feed(event):
            self.turn.draft = "\n\n".join([*self._earlier_answers, text])

    def _remember_queries(self, message: Message) -> None:
        for call in tool_uses(message):
            if call.name == RUN_QUERY:
                self._sql_by_call[call.id] = RunQueryArgs.model_validate(call.input).sql

    def _keep_results(self, results: list[ToolResultBlock]) -> None:
        for result in results:
            sql = self._sql_by_call.get(result.tool_use_id)
            if sql is not None and not result.is_error:
                self._results[query_id(sql)] = parse_result(sql, result_text(result))

    def _finish(self, result: ResultMessage) -> None:
        reply = Reply.model_validate(
            structured_output(result) or Reply.plain(result.result or "")
        )
        if reply.handoff:
            self._context.decisions.record("handoff", reply.handoff, self._question)
        opening = self._earlier_answers or [self._note]
        self.turn.text = "\n\n".join(filter(None, [*opening, reply.answer]))
        self.turn.draft = ""
        self.turn.choices = reply.choices
        self.turn.definitions = self._definitions(reply.metrics)
        self.turn.blocked = (
            None if self.turn.stopped else reply.refused or _stopped(result)
        )
        self.show_query(reply.query, reply.chart)
        self.turn.usage = usage(result, self._before)
        self.turn.trace_url = self.trace.finish(self.turn.usage.cost_usd)

    def _definitions(self, metric_names: list[str]) -> list[str]:
        known = self._context.briefs.metrics
        return [known[name] for name in dict.fromkeys(metric_names) if name in known]


def _stopped(result: ResultMessage) -> str | None:
    """Why a run ended without its reply, phrased to follow 'Refused because'."""
    if not result.is_error and result.subtype == "success":
        return None
    return STOPPED.get(
        result.subtype, f"the run failed: {result.result or result.subtype}"
    )
