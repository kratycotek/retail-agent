"""Answers being worked on right now, so their owner can steer one with a follow-up or stop it.

A follow-up goes into the running conversation with the client's query(), and the agent takes it in
at its next step; stop uses interrupt(): https://code.claude.com/docs/en/agent-sdk/python#claudesdkclient
"""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.contract import Answer
from claude_agent_sdk import ClaudeSDKClient

from agent.utils.sessions import NotOwner


class NotRunning(Exception):
    pass


class TooLate(Exception):
    """The final reply is already being written, so the message should be asked as a new question."""


@dataclass
class LiveAnswer:
    user: str
    client: ClaudeSDKClient
    turn: Answer
    pending: list[str] = field(default_factory=list)
    """Follow-ups sent but not yet taken in; the CLI echoes each one as it takes it."""

    @property
    def taking_follow_ups(self) -> bool:
        return not (self.turn.stopped or self.turn.draft or self.turn.text)

    def taken_in(self, message: str) -> None:
        if message in self.pending:
            self.pending.remove(message)

    async def steer(self, message: str) -> None:
        self.pending.append(message)
        self.turn.followups.append(message)
        await self.client.query(message)

    async def stop(self) -> None:
        """Interrupt; what the answer had done so far stays in the chat, marked as stopped."""
        self.turn.stopped = True
        self.pending.clear()
        await self.client.interrupt()


class LiveAnswers:
    def __init__(self) -> None:
        self._running: dict[str, LiveAnswer] = {}

    @contextmanager
    def running(
        self, chat_id: str, user: str, client: ClaudeSDKClient, turn: Answer
    ) -> Generator[LiveAnswer]:
        """Make the chat's answer reachable for follow-ups and stop while the block runs."""
        live = self._running[chat_id] = LiveAnswer(user, client, turn)
        try:
            yield live
        finally:
            _ = self._running.pop(chat_id, None)

    def owned(self, chat_id: str, user: str) -> LiveAnswer:
        live = self._running.get(chat_id)
        if live is None:
            raise NotRunning(chat_id)
        if live.user != user:
            raise NotOwner(chat_id)
        return live
