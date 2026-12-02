"""The decision log: every guard decision, allowed or refused, one JSON line each.

Subjects are redacted before they are written, so an email typed into a question lands as [EMAIL].
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from agent.guard.pii import redact_text

type Guard = Literal["question", "sql", "mask", "handoff"]
SUBJECT_LIMIT = 2000


class DecisionLog:
    def __init__(self, path: Path):
        self._path: Path = path

    def record(self, guard: Guard, decision: str, subject: str) -> None:
        entry = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "guard": guard,
            "decision": decision,
            "subject": redact_text(subject[:SUBJECT_LIMIT]),
        }
        with self._path.open("a") as log:
            _ = log.write(json.dumps(entry) + "\n")
