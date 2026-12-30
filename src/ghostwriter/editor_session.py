from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .model import Draft, serialize_draft

# Claude Code and Antigravity invoke skills as /<name> rather than Pi's /skill:<name>.
_SLASH_SKILL_CALLERS = frozenset({"Antigravity", "Claude Code"})
_SKILL_TOKEN = re.compile(r"(?<!\S)/skill:([a-z0-9][a-z0-9-]*)(?=$|\s)")


def detect_editor_caller(edit_path: Path, explicit_caller: str | None = None) -> str:
    """Resolve a human-readable caller name for $EDITOR (Ctrl+G) mode."""
    if explicit_caller:
        normalized = explicit_caller.strip()
        lowered = normalized.lower()
        if lowered in {"agy", "antigravity"}:
            return "Antigravity"
        if lowered in {"claude", "claude-code"}:
            return "Claude Code"
        if lowered == "pi":
            return "Pi"
        return normalized
    lowered_path = str(edit_path).lower()
    lowered_name = edit_path.name.lower()
    # Match only the prompt buffer; the text of any other file must stay literal.
    if lowered_name.startswith("claude-prompt-"):
        return "Claude Code"
    if (
        "antigravity" in lowered_path
        or "agy" in lowered_name
        or any(key.startswith("ANTIGRAVITY_") for key in os.environ)
    ):
        return "Antigravity"
    if lowered_name.startswith("pi-") or "pi-editor" in lowered_path:
        return "Pi"
    return "External Editor"


@dataclass(frozen=True, slots=True)
class EditorSession:
    """An external $EDITOR handoff (such as Ctrl+G in Claude Code, Pi, or Antigravity CLI)."""

    edit_path: Path
    cwd: Path
    caller: str = "External Editor"

    @classmethod
    def create(
        cls,
        edit_path: Path,
        *,
        cwd: Path | None = None,
        caller: str | None = None,
    ) -> EditorSession:
        resolved_edit = edit_path.expanduser()
        resolved_cwd = (cwd or Path.cwd()).expanduser().resolve()
        return cls(
            edit_path=resolved_edit,
            cwd=resolved_cwd,
            caller=detect_editor_caller(resolved_edit, caller),
        )

    def serialize(self, draft: Draft) -> str:
        text = serialize_draft(draft, self.cwd)
        if self.caller in _SLASH_SKILL_CALLERS:
            text = _SKILL_TOKEN.sub(r"/\1", text)
        return text

    def write(self, text: str) -> None:
        self.edit_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.edit_path.with_name(f".{self.edit_path.name}.ghostwriter-tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(self.edit_path)
