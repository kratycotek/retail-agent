"""The briefs in agent/prompts/, with the warehouse docs at the top of the analyst's."""

import re
from functools import cached_property
from pathlib import Path

METRIC_LINE = re.compile(r"(?m)^- \*\*(?P<name>[^*]+)\*\*(?P<rest>.*)$")


class Briefs:
    def __init__(self, prompts_dir: Path, docs_dir: Path):
        self._prompts_dir: Path = prompts_dir
        self._docs_dir: Path = docs_dir

    @cached_property
    def analyst(self) -> str:
        return "\n\n".join(
            [
                self._doc("rules.md", "query_rules"),
                self._doc("metrics.md", "metrics"),
                self._prompt("analyst"),
            ]
        )

    @cached_property
    def report_writer(self) -> str:
        return self._prompt("report_writer")

    @cached_property
    def question_guard(self) -> str:
        return self._prompt("question_guard")

    @cached_property
    def metrics(self) -> dict[str, str]:
        """Each metric's name and its one-line definition, as docs/metrics.md writes them."""
        text = (self._docs_dir / "metrics.md").read_text()
        return {
            line["name"]: f"**{line['name']}**{line['rest']}"
            for line in METRIC_LINE.finditer(text)
        }

    def _prompt(self, name: str) -> str:
        return (self._prompts_dir / f"{name}.md").read_text()

    def _doc(self, name: str, tag: str) -> str:
        return f"<{tag}>\n{(self._docs_dir / name).read_text().strip()}\n</{tag}>"
