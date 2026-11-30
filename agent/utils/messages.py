"""Reading the SDK's message stream: who sent a message, its tool calls and results, its tokens."""

from claude_agent_sdk import (
    AssistantMessage,
    Message,
    ResultMessage,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from pydantic import BaseModel, TypeAdapter

from agent.utils.json_values import JSON, Json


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
    return isinstance(message, AssistantMessage | UserMessage) and bool(
        message.parent_tool_use_id
    )


def tool_uses(message: Message) -> list[ToolUseBlock]:
    if not isinstance(message, AssistantMessage):
        return []
    return [block for block in message.content if isinstance(block, ToolUseBlock)]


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
