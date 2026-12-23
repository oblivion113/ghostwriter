from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .integrations import default_skill_directories
from .model import Draft, serialize_draft
from .targets import Skill

_ANTIGRAVITY_SKILL_TOKEN = re.compile(r"(?<!\S)/skill:([a-z0-9][a-z0-9-]*)(?=$|\s)")
_VALID_SKILL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SKILL_DIR_NAMES = (".pi", ".agents", ".agent")


def _parse_skill_frontmatter(path: Path, scope: str) -> Skill | None:
    """Read only YAML frontmatter from SKILL.md to avoid loading full skill bodies."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            head = handle.read(4096)
    except (OSError, UnicodeError):
        return None
    normalized = head.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        return None
    end_index = normalized.find("\n---", 4)
    if end_index < 0:
        return None

    lines = normalized[4:end_index].splitlines()
    values: dict[str, str] = {}
    current_key: str | None = None
    multiline_parts: list[str] = []

    def flush_multiline() -> None:
        nonlocal current_key, multiline_parts
        if current_key is not None and multiline_parts:
            values[current_key] = " ".join(part.strip() for part in multiline_parts if part.strip())
        current_key = None
        multiline_parts = []

    for line in lines:
        if current_key is not None and line.startswith(("  ", "\t")):
            multiline_parts.append(line)
            continue
        flush_multiline()
        key, separator, raw_value = line.partition(":")
        if not separator:
            continue
        field = key.strip()
        if field not in {
            "name",
            "description",
            "disable-slash-command",
            "user-invocable",
            "disable-model-invocation",
        }:
            continue
        raw = raw_value.strip()
        if raw in {">", ">-", "|", "|-"}:
            current_key = field
            multiline_parts = []
        else:
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {'"', "'"}:
                raw = raw[1:-1]
            values[field] = raw
    flush_multiline()

    name = values.get("name", "").strip()
    if not name:
        name = path.parent.name.strip()
    if not _VALID_SKILL_NAME.fullmatch(name):
        return None
    return Skill(
        name=name,
        description=values.get("description", "").strip(),
        scope=scope,
        path=path,
        frontmatter=normalized[4:end_index],
        user_invocable=values.get("disable-slash-command", "").lower() != "true"
        and values.get("user-invocable", "").lower() != "false",
        model_invocable=values.get("disable-model-invocation", "").lower() != "true",
    )


def _walk_up_to_repo_root(start: Path) -> list[Path]:
    directories: list[Path] = []
    try:
        current = start.expanduser().resolve()
    except OSError:
        return []
    home = Path.home()
    while True:
        if current == home and current != start:
            break
        directories.append(current)
        try:
            has_git = (current / ".git").exists()
        except OSError:
            has_git = False
        if has_git or current.parent == current:
            break
        current = current.parent
    return directories


def discover_local_skills(
    project_root: Path,
    *,
    global_dirs: tuple[Path, ...] = (),
) -> tuple[Skill, ...]:
    """Prefer the closest project definition, then the configured global order."""
    roots = [
        (ancestor / name / "skills", "Project")
        for ancestor in _walk_up_to_repo_root(project_root)
        for name in _SKILL_DIR_NAMES
    ]
    roots.extend((path, "Global") for path in global_dirs)
    skills: dict[str, Skill] = {}
    seen: set[Path] = set()
    for root, scope in roots:
        try:
            children = [root] if (root / "SKILL.md").is_file() else sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            try:
                candidate = child / "SKILL.md"
                if not candidate.is_file():
                    continue
                path = candidate.resolve(strict=True)
                if path in seen:
                    continue
            except (OSError, RuntimeError):
                continue
            seen.add(path)
            if skill := _parse_skill_frontmatter(path, scope):
                skills.setdefault(skill.name, skill)
    return tuple(skills.values())


def detect_editor_caller(edit_path: Path, explicit_caller: str | None = None) -> str:
    """Resolve a human-readable caller name for $EDITOR mode."""
    if explicit_caller:
        normalized = explicit_caller.strip()
        if normalized.lower() in {"agy", "antigravity"}:
            return "Antigravity"
        return normalized
    lowered_path = str(edit_path).lower()
    if (
        "antigravity" in lowered_path
        or "agy" in edit_path.name.lower()
        or any(key.startswith("ANTIGRAVITY_") for key in os.environ)
    ):
        return "Antigravity"
    return "External Editor"


def _format_directory(cwd: Path) -> str:
    try:
        return "~/" + cwd.resolve().relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return str(cwd)


@dataclass(frozen=True, slots=True)
class EditorTarget:
    """Target representing an external $EDITOR handoff (for example Antigravity CLI Ctrl+G)."""

    edit_path: Path
    cwd: Path
    integration_name: str = "External Editor"
    skills: tuple[Skill, ...] = ()

    @property
    def selection_id(self) -> str:
        return f"editor:{self.edit_path}"

    @property
    def summary(self) -> str:
        project = self.cwd.name or str(self.cwd)
        directory = _format_directory(self.cwd)
        mode_tag = (
            f"{self.integration_name} ($EDITOR)"
            if self.integration_name != "External Editor"
            else "External Editor"
        )
        return f"{mode_tag} · {project} · {directory}"

    def serialize(self, draft: Draft) -> str:
        text = serialize_draft(draft, self.cwd)
        if self.integration_name == "Antigravity":
            # Antigravity invokes skills as /<name> rather than Pi's /skill:<name>.
            text = _ANTIGRAVITY_SKILL_TOKEN.sub(r"/\1", text)
        return text

    async def inject(self, *, text: str, draft_id: str, revision: int) -> dict[str, Any]:
        del draft_id, revision
        self.edit_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.edit_path.with_name(f".{self.edit_path.name}.ghostwriter-tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(self.edit_path)
        return {"ok": True, "path": str(self.edit_path)}


class EditorTargetProvider:
    """Expose a single live $EDITOR target pinned to the invoking CLI's working directory."""

    def __init__(
        self,
        edit_path: Path,
        *,
        cwd: Path | None = None,
        caller: str | None = None,
        include_global_skills: bool = True,
    ) -> None:
        self.edit_path = edit_path.expanduser()
        self.cwd = (cwd or Path.cwd()).expanduser().resolve()
        self.integration_name = detect_editor_caller(self.edit_path, caller)
        self.include_global_skills = include_global_skills

    def discover_targets(self) -> list[EditorTarget]:
        skills = discover_local_skills(
            self.cwd,
            global_dirs=default_skill_directories() if self.include_global_skills else (),
        )
        return [
            EditorTarget(
                edit_path=self.edit_path,
                cwd=self.cwd,
                integration_name=self.integration_name,
                skills=tuple(skill for skill in skills if skill.user_invocable),
            )
        ]
