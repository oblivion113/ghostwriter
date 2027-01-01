from __future__ import annotations

import json
from pathlib import Path

import pytest

from wellspring.model import (
    Attachment,
    Draft,
    DraftStore,
    count_attachment_references,
    count_attachment_references_lines,
    format_file_reference,
    refresh_attachment_editor_paths,
    remove_token_occurrences,
    replace_attachment_token,
    serialize_draft,
)


def test_attachment_editor_paths_follow_root_and_display_mode(tmp_path: Path) -> None:
    project = tmp_path / "project"
    inside = Attachment("file", str(project / "src" / "inside.md"))
    outside = Attachment("file", str(tmp_path / "outside.md"))
    attachments = [inside, outside]

    text, changed = refresh_attachment_editor_paths(
        "Review @inside.md and @outside.md",
        attachments,
        project,
        "auto",
    )

    assert changed
    assert text == f"Review @src/inside.md and @{tmp_path.as_posix()}/outside.md"

    text, changed = refresh_attachment_editor_paths(text, attachments, project, "full")

    assert changed
    assert text == (
        f"Review @{project.as_posix()}/src/inside.md and @{tmp_path.as_posix()}/outside.md"
    )


def test_counts_and_prefix_safe_mutations_never_corrupt_longer_markers() -> None:
    folder = Attachment("directory", "/repo/src", id="dir1", editor_path="src/")
    file_item = Attachment("file", "/repo/src/app.py", id="file1", editor_path="src/app.py")
    attachments = [folder, file_item]
    text = "Check @src/app.py\nand @src/ then @src/app.py"

    assert count_attachment_references(text, attachments) == {"dir1": 1, "file1": 2}
    assert count_attachment_references_lines(text.splitlines(), attachments) == {
        "dir1": 1,
        "file1": 2,
    }

    # Replacing @src/ must not corrupt @src/app.py.
    replaced = replace_attachment_token(text, attachments, "@src/", "@lib/")
    assert replaced == "Check @src/app.py\nand @lib/ then @src/app.py"

    # Removing @src/ must not touch @src/app.py and collapses the extra horizontal space.
    removed = remove_token_occurrences(text, "@src/", attachments)
    assert removed == "Check @src/app.py\nand then @src/app.py"
    assert count_attachment_references(removed, attachments) == {"dir1": 0, "file1": 2}


def test_serialize_draft_formats_inline_quoted_and_orphaned_attachments(tmp_path: Path) -> None:
    spaced = tmp_path / "my notes.md"
    orphan = tmp_path / "extra.py"
    folder = tmp_path / "docs"
    spaced.touch()
    orphan.touch()
    folder.mkdir()

    draft = Draft(
        text="Read @my notes.md and @docs/   ",
        attachments=[
            Attachment("file", str(spaced), editor_path="my notes.md"),
            Attachment("directory", str(folder), editor_path="docs/"),
            Attachment("file", str(orphan), editor_path="extra.py"),
        ],
    )

    assert serialize_draft(draft, tmp_path) == (
        'Read @"my notes.md" and @docs/\n\nReferenced attachments:\n- @extra.py'
    )


def test_format_file_reference_rejects_unsafe_characters(tmp_path: Path) -> None:
    bad = tmp_path / 'bad"name.txt'
    with pytest.raises(ValueError, match="cannot safely represent"):
        format_file_reference(bad, tmp_path)


def test_draft_store_round_trip(tmp_path: Path) -> None:
    store = DraftStore(tmp_path / "state" / "draft.json")
    draft = Draft(
        text="hello",
        attachments=[Attachment("file", "/tmp/source", editor_path="/tmp/source")],
        revision=4,
    )

    store.save(draft)
    restored = store.load()

    assert restored.to_dict() == draft.to_dict()
    assert store.path.stat().st_mode & 0o777 == 0o600


def test_single_draft_loads_into_workspace_tabs_and_recovers_corrupt_json(tmp_path: Path) -> None:
    store = DraftStore(tmp_path / "draft.json")
    original = Draft(text="@notes", attachments=[Attachment("file", "/tmp/notes")])
    single = original.to_dict()
    single.pop("title")
    store.path.write_text(json.dumps(single), encoding="utf-8")

    workspace = store.load_workspace()
    assert workspace.drafts == [original]

    workspace.drafts.append(Draft(text="second", title="Notes"))
    workspace.active = 1
    store.save_workspace(workspace)
    assert store.load_workspace() == workspace
    assert store.load().text == "second"

    store.path.write_text("{corrupt", encoding="utf-8")
    recovered = store.load_workspace()
    assert len(recovered.drafts) == 1 and recovered.drafts[0].text == ""
    assert list(tmp_path.glob("draft.broken-*.json"))
