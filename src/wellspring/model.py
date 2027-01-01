from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal
from uuid import uuid4

AttachmentKind = Literal["file", "image", "directory"]
PathDisplay = Literal["auto", "full"]


def atomic_write_text(
    path: Path,
    content: str,
    *,
    mode: int = 0o600,
    dir_mode: int = 0o700,
    preserve_mode: bool = False,
) -> None:
    """Atomically write text using a secure temporary file in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=dir_mode)
    target_mode = mode
    if preserve_mode:
        try:
            target_mode = path.stat().st_mode & 0o777
        except OSError:
            pass
    descriptor, filename = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.tmp-")
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
        if target_mode != 0o600:
            os.chmod(temporary, target_mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(slots=True)
class Attachment:
    kind: AttachmentKind
    source_path: str
    id: str = field(default_factory=lambda: uuid4().hex)
    editor_path: str = ""

    @property
    def source(self) -> Path:
        return Path(self.source_path)

    @property
    def display_name(self) -> str:
        suffix = "/" if self.kind == "directory" else ""
        return f"{self.source.name}{suffix}"

    @property
    def display_path(self) -> str:
        return self.editor_path or self.display_name

    @property
    def editor_token(self) -> str:
        return f"@{self.display_path}"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> Attachment:
        kind = data.get("kind")
        if kind not in {"file", "image", "directory"}:
            raise ValueError(f"Unsupported attachment kind: {kind!r}")
        return cls(
            kind=kind,
            source_path=data["source_path"],
            id=data.get("id") or uuid4().hex,
            editor_path=data.get("editor_path", ""),
        )


def format_attachment_editor_path(
    source: Path,
    root: Path,
    *,
    is_directory: bool,
    path_display: PathDisplay,
) -> str:
    if path_display == "auto" and source.is_relative_to(root):
        value = source.relative_to(root).as_posix()
    else:
        value = source.as_posix()
    return value + ("/" if is_directory and not value.endswith("/") else "")


def refresh_attachment_editor_paths(
    text: str,
    attachments: list[Attachment],
    root: Path,
    path_display: PathDisplay,
) -> tuple[str, bool]:
    """Update persisted marker paths without letting one marker replace another's prefix."""
    sources = [attachment.source.resolve() for attachment in attachments]
    desired = [
        format_attachment_editor_path(
            source,
            root,
            is_directory=attachment.kind == "directory",
            path_display=path_display,
        )
        for attachment, source in zip(attachments, sources, strict=True)
    ]
    duplicates = {path for path, count in Counter(desired).items() if count > 1}
    if duplicates:
        desired = [
            format_attachment_editor_path(
                source,
                root,
                is_directory=attachment.kind == "directory",
                path_display="full" if path in duplicates else path_display,
            )
            for attachment, source, path in zip(attachments, sources, desired, strict=True)
        ]

    updates = [
        (attachment, attachment.editor_token, editor_path)
        for attachment, editor_path in zip(attachments, desired, strict=True)
        if attachment.editor_path != editor_path
    ]
    if not updates:
        return text, False

    placeholders: list[tuple[str, str]] = []
    for attachment, old_token, editor_path in sorted(
        updates,
        key=lambda update: len(update[1]),
        reverse=True,
    ):
        placeholder = f"__WS_MARKER_UPDATE_{attachment.id}__"
        text = text.replace(old_token, placeholder)
        attachment.editor_path = editor_path
        placeholders.append((placeholder, attachment.editor_token))
    for placeholder, new_token in placeholders:
        text = text.replace(placeholder, new_token)
    return text, True


def _ordered_attachments(attachments: Sequence[Attachment]) -> list[Attachment]:
    return sorted(attachments, key=lambda item: len(item.editor_token), reverse=True)


def _token_pattern(attachments: Sequence[Attachment]) -> re.Pattern[str] | None:
    tokens = sorted(
        dict.fromkeys(item.editor_token for item in attachments if item.editor_token),
        key=len,
        reverse=True,
    )
    if not tokens:
        return None
    return re.compile("|".join(re.escape(token) for token in tokens))


def count_attachment_references(text: str, attachments: Sequence[Attachment]) -> dict[str, int]:
    """Count non-overlapping occurrences of each attachment token, longest token first."""
    if not attachments:
        return {}
    counts = {attachment.id: 0 for attachment in attachments}
    if not text or "@" not in text:
        return counts
    remaining = text
    for attachment in _ordered_attachments(attachments):
        token = attachment.editor_token
        occurrences = remaining.count(token)
        counts[attachment.id] = occurrences
        if occurrences:
            remaining = remaining.replace(token, f"\0{attachment.id}\0")
    return counts


def count_attachment_references_lines(
    lines: Sequence[str],
    attachments: Sequence[Attachment],
) -> dict[str, int]:
    """Count non-overlapping occurrences across document lines without joining full text."""
    if not attachments:
        return {}
    ordered = _ordered_attachments(attachments)
    counts = {attachment.id: 0 for attachment in ordered}
    for line in lines:
        if "@" not in line:
            continue
        remaining = line
        for attachment in ordered:
            token = attachment.editor_token
            if token in remaining:
                occurrences = remaining.count(token)
                counts[attachment.id] += occurrences
                remaining = remaining.replace(token, f"\0{attachment.id}\0")
    return counts


def replace_attachment_token(
    text: str,
    attachments: Sequence[Attachment],
    old_token: str,
    new_token: str,
) -> str:
    """Replace old_token without corrupting longer attachment markers that share its prefix."""
    if not old_token or old_token not in text:
        return text
    pattern = _token_pattern(attachments)
    if pattern is None:
        return text.replace(old_token, new_token)
    return pattern.sub(
        lambda match: new_token if match.group(0) == old_token else match.group(0),
        text,
    )


def remove_token_occurrences(
    text: str,
    token: str,
    attachments: Sequence[Attachment] = (),
) -> str:
    """Remove every non-prefix occurrence of an inline token while preserving line breaks."""
    if not token or token not in text:
        return text
    pattern = _token_pattern(attachments) if attachments else None
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        ending = ""
        body = line
        if body.endswith("\r\n"):
            ending = "\r\n"
            body = body[:-2]
        elif body.endswith(("\n", "\r")):
            ending = body[-1]
            body = body[:-1]
        if token in body:
            if pattern is not None:
                updated = pattern.sub(
                    lambda match: "" if match.group(0) == token else match.group(0),
                    body,
                )
            else:
                updated = body.replace(token, "")
            # Collapse double horizontal spaces introduced where an inline token was deleted.
            updated = re.sub(r"(?<=\S) {2,}", " ", updated)
            updated = re.sub(r"^ (?=\S)", "", updated) if body.startswith(token) else updated
            body = updated
        lines.append(body + ending)
    return "".join(lines)


@dataclass(slots=True)
class Draft:
    text: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid4().hex)
    revision: int = 0
    title: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "version": 5,
            "id": self.id,
            "revision": self.revision,
            "title": self.title,
            "text": self.text,
            "attachments": [attachment.to_dict() for attachment in self.attachments],
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Draft:
        raw_attachments = data.get("attachments", [])
        attachments = [
            Attachment.from_dict(item)
            for item in raw_attachments
            if isinstance(item, dict)
        ]
        return cls(
            text=str(data.get("text", "")),
            attachments=attachments,
            id=str(data.get("id") or uuid4().hex),
            revision=int(data.get("revision", 0)),
            title=str(data.get("title", "")),
        )


def _relative_or_absolute_path(path: Path, cwd: Path) -> str:
    resolved = path.expanduser().resolve()
    try:
        return resolved.relative_to(cwd.expanduser().resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def format_file_reference(path: Path, cwd: Path) -> str:
    """Format a path as an @reference relative to cwd, quoting paths with whitespace."""
    resolved = path.expanduser().resolve()
    value = _relative_or_absolute_path(resolved, cwd)
    if resolved.is_dir() and not value.endswith("/"):
        value += "/"
    if '"' in value or "\n" in value or "\r" in value:
        raise ValueError(f"File references cannot safely represent this path: {value!r}")
    return f'@"{value}"' if any(character.isspace() for character in value) else f"@{value}"


def serialize_draft(draft: Draft, cwd: Path) -> str:
    """Serialize a draft with @path attachment references, preserving text formatting."""
    text = draft.text.rstrip()
    inline_ids: set[str] = set()
    replacements: list[tuple[str, str]] = []
    for attachment in _ordered_attachments(draft.attachments):
        if attachment.editor_token not in text:
            continue
        placeholder = f"__WS_SERIALIZED_ATTACHMENT_{attachment.id}__"
        text = text.replace(attachment.editor_token, placeholder)
        replacements.append((placeholder, format_file_reference(attachment.source, cwd)))
        inline_ids.add(attachment.id)
    for placeholder, reference in replacements:
        text = text.replace(placeholder, reference)

    orphaned_references = [
        format_file_reference(attachment.source, cwd)
        for attachment in draft.attachments
        if attachment.id not in inline_ids
    ]
    if not orphaned_references:
        return text

    attachment_block = "Referenced attachments:\n" + "\n".join(
        f"- {reference}" for reference in orphaned_references
    )
    return f"{text}\n\n{attachment_block}" if text else attachment_block


@dataclass(slots=True)
class DraftWorkspace:
    drafts: list[Draft]
    active: int = 0


class DraftStore:
    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from platformdirs import user_state_path

            path = user_state_path("wellspring") / "draft.json"
        self.path = path

    def load(self) -> Draft:
        workspace = self.load_workspace()
        return workspace.drafts[workspace.active]

    def load_workspace(self) -> DraftWorkspace:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise TypeError("Draft root must be an object")
            if "drafts" not in data:
                return DraftWorkspace([Draft.from_dict(data)])
            items = data["drafts"]
            if (
                not isinstance(items, list)
                or not items
                or not all(isinstance(item, dict) for item in items)
            ):
                raise ValueError("Invalid draft list")
            active = int(data.get("active", 0))
            return DraftWorkspace(
                [Draft.from_dict(item) for item in items],
                active if 0 <= active < len(items) else 0,
            )
        except FileNotFoundError:
            return DraftWorkspace([Draft()])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            broken = self.path.with_suffix(f".broken-{os.getpid()}.json")
            try:
                self.path.replace(broken)
            except OSError:
                pass
            return DraftWorkspace([Draft()])

    def save(self, draft: Draft) -> None:
        self.save_workspace(DraftWorkspace([draft]))

    def save_workspace(self, workspace: DraftWorkspace) -> None:
        data = {
            "version": 6,
            "active": workspace.active,
            "drafts": [draft.to_dict() for draft in workspace.drafts],
        }
        atomic_write_text(
            self.path,
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            mode=0o600,
        )
