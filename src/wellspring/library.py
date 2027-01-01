from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

PROMPT_REFERENCE_PATTERN = re.compile(r"(?<!\S)/prompt:([A-Za-z0-9][A-Za-z0-9._-]*)(?=$|\s)")
_VALID_PROMPT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VALID_SKILL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SKILL_DIR_NAMES = (".pi", ".agents", ".agent", ".claude")
_SKILL_FIELDS = frozenset(
    {
        "name",
        "description",
        "disable-slash-command",
        "user-invocable",
        "disable-model-invocation",
    }
)
_PROMPT_FIELDS = frozenset({"name", "description"})


def parse_frontmatter(
    content: str,
    allowed_fields: Collection[str],
) -> tuple[dict[str, str], str, str] | None:
    """Parse simple YAML-style Markdown frontmatter, returning (fields, header, body)."""
    normalized = content.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        return None
    end_index = normalized.find("\n---", 4)
    if end_index < 0:
        return None

    header = normalized[4:end_index]
    values: dict[str, str] = {}
    current_key: str | None = None
    multiline_parts: list[str] = []

    def flush_multiline() -> None:
        nonlocal current_key, multiline_parts
        if current_key is not None and multiline_parts:
            values[current_key] = " ".join(part.strip() for part in multiline_parts if part.strip())
        current_key = None
        multiline_parts = []

    for line in header.splitlines():
        if current_key is not None and line.startswith(("  ", "\t")):
            multiline_parts.append(line)
            continue
        flush_multiline()
        key, separator, raw_value = line.partition(":")
        if not separator:
            continue
        field = key.strip()
        if field not in allowed_fields:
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
    return values, header, normalized[end_index + 4 :].strip()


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


def _parse_skill_file(path: Path, scope: str) -> Skill | None:
    """Read only the head of SKILL.md so full skill bodies are never loaded."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            head = handle.read(4096)
    except (OSError, UnicodeError):
        return None
    parsed = parse_frontmatter(head, _SKILL_FIELDS)
    if parsed is None:
        return None
    values, header, _ = parsed
    name = values.get("name", "").strip() or path.parent.name.strip()
    if not _VALID_SKILL_NAME.fullmatch(name):
        return None
    return Skill(
        name=name,
        description=values.get("description", "").strip(),
        scope=scope,
        path=path,
        frontmatter=header,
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
            if skill := _parse_skill_file(path, scope):
                skills.setdefault(skill.name, skill)
    return tuple(skills.values())


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    name: str
    description: str
    content: str
    path: Path
    frontmatter: str = ""

    @property
    def reference(self) -> str:
        return f"/prompt:{self.name}"


def load_prompt_templates(directory: Path) -> list[PromptTemplate]:
    """Load simple Markdown prompt templates from one directory, non-recursively."""
    directory = directory.expanduser()
    try:
        paths = sorted(directory.iterdir(), key=lambda path: path.name)
    except OSError:
        return []

    templates: list[PromptTemplate] = []
    names: set[str] = set()
    for path in paths:
        if not path.name.endswith(".md") or not path.is_file():
            continue
        try:
            raw_content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        parsed = parse_frontmatter(raw_content, _PROMPT_FIELDS)
        if parsed is None:
            continue
        values, header, body = parsed
        name = values.get("name", "")
        if not _VALID_PROMPT_NAME.fullmatch(name) or name in names:
            continue
        templates.append(
            PromptTemplate(
                name=name,
                description=values.get("description", ""),
                content=body,
                path=path,
                frontmatter=header,
            )
        )
        names.add(name)
    return templates


def expand_prompt_references(
    text: str,
    templates: list[PromptTemplate],
) -> tuple[str, tuple[str, ...]]:
    """Replace all known prompt references and report missing template names."""
    by_name = {template.name: template for template in templates}
    missing = tuple(
        dict.fromkeys(
            match.group(1)
            for match in PROMPT_REFERENCE_PATTERN.finditer(text)
            if match.group(1) not in by_name
        )
    )
    if missing:
        return text, missing
    return (
        PROMPT_REFERENCE_PATTERN.sub(
            lambda match: by_name[match.group(1)].content,
            text,
        ),
        (),
    )
