import json
from pathlib import Path

from wellspring.model import Attachment, Draft
from wellspring.storage import DraftStore, clear_legacy_image_cache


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


def test_single_draft_migrates_to_tabs_without_losing_attachments(tmp_path: Path) -> None:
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
    assert store.path.stat().st_mode & 0o777 == 0o600


def test_legacy_image_cache_is_removed(tmp_path: Path) -> None:
    cache = tmp_path / "images"
    cache.mkdir()
    (cache / "large-image.png").write_bytes(b"cached")

    clear_legacy_image_cache(cache)

    assert not cache.exists()
