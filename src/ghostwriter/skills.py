from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_VALID_SKILL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SKILL_DIR_NAMES = (".pi", ".agents", ".agent", ".claude")


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    description: str = ""
    scope: str = "Project"
    path: Path | None = None
    frontmatter: str = ""
    user_invocable: bool = True
    model_invocable: bool = True

    @property
    def token(self) -> str:
        return f"/skill:{self.name}"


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
