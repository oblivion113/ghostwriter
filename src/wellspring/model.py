from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal
from uuid import uuid4

AttachmentKind = Literal["file", "image", "directory"]
PathDisplay = Literal["auto", "full"]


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

    @property
    def legacy_editor_token(self) -> str:
        safe_name = self.source.name.replace("[", "(").replace("]", ")")
        return f"[[GW:{self.kind}:{self.id[:12]}:{safe_name}]]"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> Attachment:
        kind = data.get("kind")
        source_path = data["source_path"]
        if kind == "file" and Path(source_path).is_dir():
            kind = "directory"
        if kind not in {"file", "image", "directory"}:
            raise ValueError(f"Unsupported attachment kind: {kind!r}")
        return cls(
            kind=kind,
            source_path=source_path,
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
            for attachment, source, path in zip(
                attachments,
                sources,
                desired,
                strict=True,
            )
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
        text = str(data.get("text", ""))
        version = int(data.get("version", 1))
        if version < 2:
            for attachment in attachments:
                text = text.replace(attachment.legacy_editor_token, attachment.editor_token)
        if 2 <= version < 4:
            for attachment in attachments:
                if attachment.kind == "directory" and attachment.editor_token not in text:
                    text = text.replace(f"@{attachment.source.name}", attachment.editor_token)
        return cls(
            text=text,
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
    for attachment in sorted(
        draft.attachments,
        key=lambda item: len(item.editor_token),
        reverse=True,
    ):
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


def count_attachment_references(text: str, attachments: list[Attachment]) -> dict[str, int]:
    """Count non-overlapping occurrences of each attachment token, longest token first."""
    if not attachments or not text:
        return {attachment.id: 0 for attachment in attachments}
    remaining = text
    counts: dict[str, int] = {}
    for attachment in sorted(
        attachments,
        key=lambda item: len(item.editor_token),
        reverse=True,
    ):
        token = attachment.editor_token
        occurrences = remaining.count(token)
        counts[attachment.id] = occurrences
        if occurrences:
            remaining = remaining.replace(token, f"\0{attachment.id}\0")
    return counts
