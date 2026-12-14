"""Past chats: list a user's chats, reopen one with its turns, and fork one into a new chat.

Claude keeps the conversation itself; this keeps what the UI drew for each turn, so a reopened chat
looks as it did. A fork copies Claude's session with the SDK's fork_session, so both chats carry on
separately: https://code.claude.com/docs/en/agent-sdk/sessions
"""

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

from app.contract import Answer
from claude_agent_sdk import fork_session
from pydantic import BaseModel, TypeAdapter

from agent.utils.sessions import NotOwner, Saved, Sessions


class NoSuchChat(Exception):
    pass


class Turn(BaseModel):
    question: str
    answer: Answer


class ChatSummary(BaseModel):
    chat_id: str
    title: str
    updated_at: datetime | None
    forked_from: str | None

    @classmethod
    def of(cls, chat_id: str, saved: Saved) -> "ChatSummary":
        return cls(
            chat_id=chat_id,
            title=saved.shown_title,
            updated_at=saved.updated_at,
            forked_from=saved.forked_from,
        )


class Chat(ChatSummary):
    turns: list[Turn]


class ChatHistory:
    """Each chat's turns as the UI drew them, one file per chat, next to its saved session."""

    _turns_format: ClassVar[TypeAdapter[list[Turn]]] = TypeAdapter(list[Turn])

    def __init__(self, sessions: Sessions, folder: Path):
        self._sessions: Sessions = sessions
        self._folder: Path = folder

    def record(self, chat_id: str, saved: Saved, question: str, answer: Answer) -> None:
        """Save a finished turn: the chat's latest session, and what the UI drew for it.

        The raw SDK messages and the draft are left out: they only matter while the answer streams.
        """
        self._sessions.save(chat_id, saved)
        kept = answer.model_copy(update={"messages": [], "draft": ""})
        self._save_turns(
            chat_id, [*self._turns(chat_id), Turn(question=question, answer=kept)]
        )

    def of_user(self, user: str) -> list[ChatSummary]:
        """The user's chats, most recently used first."""
        mine = [
            ChatSummary.of(chat_id, saved)
            for chat_id, saved in self._sessions.all().items()
            if saved.user == user
        ]
        oldest = datetime.min.replace(tzinfo=UTC)
        return sorted(mine, key=lambda chat: chat.updated_at or oldest, reverse=True)

    def open(self, chat_id: str, user: str) -> Chat:
        summary = ChatSummary.of(chat_id, self._owned(chat_id, user))
        return Chat.model_validate(
            summary.model_dump() | {"turns": self._turns(chat_id)}
        )

    async def fork(self, chat_id: str, user: str) -> ChatSummary:
        """Copy a chat into a new one that continues from the same point; the original stays as it was.

        The SDK copies the conversation into a new session on disk; no model call is made.
        """
        async with self._sessions.lock(chat_id):
            source = self._owned(chat_id, user)
            if source.session_id is None:
                raise NoSuchChat(chat_id)
            forked = await asyncio.to_thread(fork_session, source.session_id)
            copy_id = str(uuid.uuid4())
            copy = source.forked(forked.session_id, chat_id)
            self._sessions.save(copy_id, copy)
            self._save_turns(copy_id, self._turns(chat_id))
        return ChatSummary.of(copy_id, copy)

    def _owned(self, chat_id: str, user: str) -> Saved:
        saved = self._sessions.get(chat_id)
        if saved is None:
            raise NoSuchChat(chat_id)
        if saved.user != user:
            raise NotOwner(chat_id)
        return saved

    def _turns(self, chat_id: str) -> list[Turn]:
        try:
            return self._turns_format.validate_json(self._path(chat_id).read_bytes())
        except (ValueError, FileNotFoundError):
            return []

    def _save_turns(self, chat_id: str, turns: list[Turn]) -> None:
        """Write the turns; a chat whose id isn't a UUID, such as the command line's, carries on unlisted."""
        try:
            path = self._path(chat_id)
        except ValueError:
            return
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        _ = tmp.write_bytes(self._turns_format.dump_json(turns))
        _ = tmp.replace(path)

    def _path(self, chat_id: str) -> Path:
        """Only a UUID becomes a file name, so no chat id can point elsewhere."""
        return self._folder / f"{uuid.UUID(chat_id)}.json"
