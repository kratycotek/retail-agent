"""The steps the chat shows: Claude's tool calls, thoughts and notes, with each result as it returns."""

import json
import re
from typing import Literal

from app.contract import Answer, Step
from claude_agent_sdk import (
    ContentBlock,
    Message,
    TaskNotificationMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from pydantic import BaseModel

from agent.utils.messages import (
    as_json,
    assistant_blocks,
    from_subagent,
    result_text,
    tool_results,
)

HIDDEN_TOOLS = {"StructuredOutput"}
DELEGATE_TOOLS = {"Agent", "Task"}
SERVER_PREFIX = re.compile(r"^mcp__\w+?__")
REPORT_START = "The report follows:"
LABEL_LIMIT = 90
RESULT_LIMIT = 100


class StepArgs(BaseModel):
    sql: str = ""
    subagent_type: str = "agent"


def record_steps(turn: Answer, message: Message) -> None:
    """Log the message for the message panel, then turn what the analyst did into steps."""
    panel_entry = as_json(message)
    if isinstance(panel_entry, dict):
        turn.messages.append(dict(panel_entry))
    if from_subagent(message):
        return
    if isinstance(message, TaskNotificationMessage):
        _note_subagent_usage(turn, message)
    for block in assistant_blocks(message):
        if step := _step_for(block):
            turn.steps.append(step)
    for result in tool_results(message):
        if step := _step_by_call(turn, result.tool_use_id):
            _finish(step, result)


def _step_for(block: ContentBlock) -> Step | None:
    if isinstance(block, ToolUseBlock) and block.name not in HIDDEN_TOOLS:
        return _started(block)
    if isinstance(block, ThinkingBlock) and block.thinking.strip():
        return _written("thinking", block.thinking)
    if isinstance(block, TextBlock) and block.text.strip():
        return _written("note", block.text)
    return None


def _started(call: ToolUseBlock) -> Step:
    name = SERVER_PREFIX.sub("", call.name)
    args = StepArgs.model_validate(call.input)
    if name in DELEGATE_TOOLS:
        name, label = "delegate", args.subagent_type
    else:
        label = args.sql or json.dumps(call.input)
    step = Step(tool=name, input=_one_line(label), full_input=call.input)
    step.tool_use_id = call.id
    return step


def _written(kind: Literal["thinking", "note"], text: str) -> Step:
    """A thought or note Claude wrote between tool calls; its full text opens under it."""
    step = Step(kind=kind, tool=kind, input=_one_line(text))
    step.done("", text.strip())
    return step


def _finish(step: Step, result: ToolResultBlock) -> None:
    """Close the step with its first line; a report's first line comes after the SDK's framing note."""
    text = result_text(result)
    shown = text.split(REPORT_START, 1)[-1] if step.tool == "delegate" else text
    failed = bool(result.is_error)
    step.done(
        _first_line(shown, "failed" if failed else "nothing found"), text, ok=not failed
    )


def _note_subagent_usage(turn: Answer, message: TaskNotificationMessage) -> None:
    """Show on the delegate step what the subagent used, once it has finished."""
    step = _step_by_call(turn, message.tool_use_id or "")
    if step and message.usage:
        tokens, seconds = (
            message.usage["total_tokens"],
            message.usage["duration_ms"] / 1000,
        )
        step.meta = f"{tokens:,} tokens · {seconds:.1f} s"


def _step_by_call(turn: Answer, tool_use_id: str) -> Step | None:
    return next((step for step in turn.steps if step.tool_use_id == tool_use_id), None)


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:LABEL_LIMIT]


def _first_line(text: str, otherwise: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0][:RESULT_LIMIT] if lines else otherwise
