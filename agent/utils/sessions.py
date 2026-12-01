"""Which Claude session continues each chat, whose chat it is, and the load it started on.

The SDK keeps the conversation itself: https://code.claude.com/docs/en/agent-sdk/sessions
"""

import asyncio
import os
from collections import defaultdict
from pathlib import Path
from typing import ClassVar, NamedTuple

from app.contract import Answer
from claude_agent_sdk import ResultMessage
from pydantic import BaseModel, TypeAdapter

RELOADED = "The warehouse has been reloaded since this chat began, so I started a fresh session."
FACT_LENGTH = 300


class NotOwner(Exception):
    pass


class Saved(BaseModel):
    """A chat's session, owner, the load it began on, its running cost and the facts its answers rest on.

    The facts travel with each follow-up, so exact figures survive the CLI summarising a long session.
    """

    user: str
    loaded_at: str
    session_id: str | None = None
    spent: float = 0.0
    facts: list[str] = []

    def prompt(self, question: str) -> str:
        if not self.facts:
            return question
        facts = "\n".join(f"- {fact}" for fact in self.facts)
        return (
            f"<facts>\nEarlier answers in this chat:\n{facts}\n</facts>\n\n{question}"
        )

    def answered(
        self, result: ResultMessage, question: str, turn: Answer, facts_kept: int
    ) -> "Saved":
        """The chat after this answer: its session, cost so far, and the answer as a fact if a query backs it."""
        facts = self.facts
        if turn.sql and not turn.blocked:
            facts = [*facts, f"{question} -> {turn.text[:FACT_LENGTH]}"][-facts_kept:]
        return Saved(
            user=self.user,
            loaded_at=self.loaded_at,
            session_id=result.session_id,
            spent=result.total_cost_usd or 0.0,
            facts=facts,
        )


class Lookup(NamedTuple):
    saved: Saved
    note: str | None


class Sessions:
    """The chats' sessions on disk, with one lock per chat so it answers one question at a time."""

    _format: ClassVar[TypeAdapter[dict[str, Saved]]] = TypeAdapter(dict[str, Saved])

    def __init__(self, path: Path):
        self._path: Path = path
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def lock(self, chat_id: str) -> asyncio.Lock:
        return self._locks[chat_id]

    def lookup(self, chat_id: str, user: str, loaded_at: str) -> Lookup:
        """The chat to continue; a new one when there is none, or when the data changed since it began."""
        saved = self._load().get(chat_id)
        fresh = Saved(user=user, loaded_at=loaded_at)
        if saved is None:
            return Lookup(fresh, None)
        if saved.user != user:
            raise NotOwner(chat_id)
        if saved.loaded_at != loaded_at:
            return Lookup(fresh, RELOADED)
        return Lookup(saved, None)

    def save(self, chat_id: str, saved: Saved) -> None:
        chats = self._load() | {chat_id: saved}
        tmp = self._path.with_suffix(".tmp")
        _ = tmp.write_bytes(self._format.dump_json(chats, indent=2))
        os.replace(tmp, self._path)

    def _load(self) -> dict[str, Saved]:
        try:
            return self._format.validate_json(self._path.read_bytes())
        except (FileNotFoundError, ValueError):
            return {}
