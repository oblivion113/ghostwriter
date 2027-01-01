from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .model import Draft, atomic_write_text, serialize_draft

# Claude Code and Antigravity invoke skills as /<name> rather than Pi's /skill:<name>.
_SLASH_SKILL_CALLERS = frozenset({"Antigravity", "Claude Code"})
_SKILL_TOKEN = re.compile(r"(?<!\S)/skill:([a-z0-9][a-z0-9-]*)(?=$|\s)")


def _clipboard_commands() -> Sequence[list[str]]:
    if sys.platform == "darwin":
        return (["pbcopy"],)
    if sys.platform == "win32":
        return (["clip"],)
    return (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    )


def copy_to_system_clipboard(text: str) -> bool:
    """Copy text to the OS clipboard using a native utility; return True on success."""
    data = text.encode("utf-8")
    for command in _clipboard_commands():
        executable = shutil.which(command[0])
        if executable is None:
            continue
        try:
            result = subprocess.run(
                [executable, *command[1:]],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return True
    return False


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
    if lowered_name.startswith(("antigravity-prompt-", "jetski-prompt-")):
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
        atomic_write_text(self.edit_path, text, dir_mode=0o755, preserve_mode=True)
