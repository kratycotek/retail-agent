"""Reading the SDK's message stream: who sent a message, its blocks, tool calls and results, its tokens."""

import dataclasses
from typing import cast

from claude_agent_sdk import (
    AssistantMessage,
    ContentBlock,
    Message,
    ResultMessage,
    StreamEvent,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from pydantic import BaseModel, TypeAdapter

from agent.utils.json_values import JSON, Json

PANEL_TEXT_LIMIT = 4000


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def sent(self) -> int:
        return self.input_tokens + self.cache_read_input_tokens


class TextPart(BaseModel):
    text: str = ""


TEXT_PARTS: TypeAdapter[list[TextPart]] = TypeAdapter(list[TextPart])


def from_subagent(message: Message) -> bool:
    if isinstance(message, AssistantMessage | UserMessage | StreamEvent):
        return bool(message.parent_tool_use_id)
    return False


def assistant_blocks(message: Message) -> list[ContentBlock]:
    return message.content if isinstance(message, AssistantMessage) else []


def tool_uses(message: Message) -> list[ToolUseBlock]:
    return [
        block for block in assistant_blocks(message) if isinstance(block, ToolUseBlock)
    ]


def tool_results(message: Message) -> list[ToolResultBlock]:
    if not isinstance(message, UserMessage) or isinstance(message.content, str):
        return []
    return [block for block in message.content if isinstance(block, ToolResultBlock)]


def result_text(block: ToolResultBlock) -> str:
    if isinstance(block.content, str):
        return block.content
    return "".join(
        part.text for part in TEXT_PARTS.validate_python(block.content or [])
    )


def structured_output(result: ResultMessage) -> Json:
    """The reply the output_format schema asked for, or None; the SDK types it as Any."""
    return JSON.validate_python(result.structured_output)  # pyright: ignore[reportAny]


def as_json(value: object) -> Json:
    """An SDK message as plain JSON for the message panel, each message and block named by its class."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields: dict[str, object] = vars(value)
        return {"type": type(value).__name__} | {
            name: as_json(item) for name, item in fields.items()
        }
    if isinstance(value, dict):
        items = cast("dict[object, object]", value)
        return {str(key): as_json(item) for key, item in items.items()}
    if isinstance(value, list | tuple):
        values = cast("list[object] | tuple[object, ...]", value)
        return [as_json(item) for item in values]
    if isinstance(value, str):
        return (
            value if len(value) <= PANEL_TEXT_LIMIT else value[:PANEL_TEXT_LIMIT] + "…"
        )
    if isinstance(value, int | float | bool) or value is None:
        return value
    return str(value)
