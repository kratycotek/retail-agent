"""The settings a run reads when it starts, and the state every question shares."""

import functools
import os
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from agent.guard.log import DecisionLog
from agent.utils.briefs import Briefs
from agent.utils.sessions import Sessions
from agent.utils.warehouse import Warehouse


class Settings(BaseModel):
    database_url: str = ""
    prompts_dir: Path = Path("agent/prompts")
    docs_dir: Path = Path("docs")
    sessions_file: Path = Path(".sessions.json")
    decisions_file: Path = Path(".decisions.jsonl")
    traces_dir: Path = Path(".traces")
    max_rows: int = 50
    timeout_s: int = 10
    guard_model: str = "claude-haiku-5-5"
    max_turns: int = 20
    max_budget_usd: float = 0.50
    facts_kept: int = 5

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(database_url=os.environ.get("DATABASE_URL", ""))


@dataclass
class Context:
    settings: Settings
    warehouse: Warehouse
    sessions: Sessions
    briefs: Briefs
    decisions: DecisionLog

    @classmethod
    def from_settings(cls, settings: Settings) -> "Context":
        return cls(
            settings=settings,
            warehouse=Warehouse(
                settings.database_url, settings.max_rows, settings.timeout_s
            ),
            sessions=Sessions(settings.sessions_file),
            briefs=Briefs(settings.prompts_dir, settings.docs_dir),
            decisions=DecisionLog(settings.decisions_file),
        )

    def close(self) -> None:
        self.warehouse.close()


@functools.cache
def shared() -> Context:
    """The process's one context, built on first use."""
    return Context.from_settings(Settings.from_environment())
