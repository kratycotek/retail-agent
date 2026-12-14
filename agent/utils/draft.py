"""The reply's answer as it streams in, word by word, from the SDK's partial messages.

The structured reply arrives as the input of the StructuredOutput tool, a JSON object streamed in
pieces; the draft is its `answer` string so far. https://code.claude.com/docs/en/agent-sdk/streaming-output
"""

import re

from claude_agent_sdk import StreamEvent
from pydantic import BaseModel, TypeAdapter

REPLY_TOOL = "StructuredOutput"
ANSWER_START = re.compile(r'"answer"\s*:\s*"')
COMPLETE_STRING_PART = re.compile(r'(?:[^"\\]|\\u[0-9a-fA-F]{4}|\\[^u])*')
JSON_STRING: TypeAdapter[str] = TypeAdapter(str)


class StartedBlock(BaseModel):
    type: str = ""
    name: str = ""


class Delta(BaseModel):
    type: str = ""
    partial_json: str = ""


class ApiEvent(BaseModel):
    """The parts of a raw API stream event the draft reads."""

    type: str = ""
    index: int | None = None
    content_block: StartedBlock = StartedBlock()
    delta: Delta = Delta()

    @property
    def starts_reply(self) -> bool:
        return (
            self.type == "content_block_start"
            and self.content_block.type == "tool_use"
            and self.content_block.name == REPLY_TOOL
        )


def partial_answer(reply_json: str) -> str:
    """The `answer` string so far, from the reply's JSON while it is still arriving.

    Only whole characters and whole escapes are read, so an escape the stream has cut in half waits
    for the next piece.
    """
    start = ANSWER_START.search(reply_json)
    if not start:
        return ""
    so_far = COMPLETE_STRING_PART.match(reply_json, start.end())
    try:
        return JSON_STRING.validate_json(f'"{so_far.group() if so_far else ""}"')
    except ValueError:
        return ""


class DraftStream:
    """Follow the analyst's stream events and keep the reply's answer as it grows."""

    def __init__(self) -> None:
        self._reply_block: int | None = None
        self._reply_json: str = ""

    def feed(self, event: StreamEvent) -> str | None:
        """The new draft when this event extends it, otherwise None."""
        if event.parent_tool_use_id:
            return None
        data = ApiEvent.model_validate(event.event)
        if data.type == "message_start":
            self._reply_block = None
        elif data.starts_reply:
            self._reply_block, self._reply_json = data.index, ""
        elif self._extends_reply(data):
            self._reply_json += data.delta.partial_json
            return partial_answer(self._reply_json)
        return None

    def _extends_reply(self, data: ApiEvent) -> bool:
        return (
            data.type == "content_block_delta"
            and data.index == self._reply_block
            and data.delta.type == "input_json_delta"
        )
