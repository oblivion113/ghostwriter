from __future__ import annotations

import pytest

from ghostwriter.model import Attachment
from ghostwriter.rewrite import AttachmentProtector, PlaceholderIntegrityError


def attachment() -> Attachment:
    return Attachment(
        "file",
        "/private/notes/secret plan.md",
        id="abcdef1234567890",
    )


def test_attachment_contents_and_filename_are_not_sent() -> None:
    item = attachment()
    original = f"Read {item.editor_token} before answering."
    protector = AttachmentProtector(original, [item], nonce="TESTNONCE")

    protected = protector.protect(original)

    assert protected == "Read __GW_TESTNONCE_ATTACHMENT_0000__ before answering."
    assert "secret plan.md" not in protected
    assert protector.restore(protected) == original


def test_restore_rejects_missing_or_duplicated_placeholders() -> None:
    item = attachment()
    original = f"Read {item.editor_token}."
    protector = AttachmentProtector(original, [item], nonce="TESTNONCE")
    placeholder = "__GW_TESTNONCE_ATTACHMENT_0000__"

    with pytest.raises(PlaceholderIntegrityError, match="changed protected"):
        protector.restore("Read nothing.")
    with pytest.raises(PlaceholderIntegrityError, match="duplicated"):
        protector.restore(f"{placeholder} {placeholder}")


def test_protect_rejects_locally_deleted_attachment_marker() -> None:
    item = attachment()
    protector = AttachmentProtector(item.editor_token, [item], nonce="TESTNONCE")

    with pytest.raises(PlaceholderIntegrityError, match="marker count changed"):
        protector.protect("marker was deleted")


def test_prefix_overlapping_and_repeated_attachments_protect_and_restore_cleanly() -> None:
    folder = Attachment("directory", "/repo/src", id="dir1", editor_path="src/")
    file_item = Attachment("file", "/repo/src/app.py", id="file1", editor_path="src/app.py")
    original = "Inspect @src/app.py, then check @src/ and compare with @src/app.py again."
    protector = AttachmentProtector(original, [folder, file_item], nonce="TESTNONCE")

    protected = protector.protect(original)

    assert "@src/" not in protected
    assert "@src/app.py" not in protected
    assert len(protector.bindings) == 3
    assert protector.restore(protected) == original
