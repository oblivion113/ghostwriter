from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest

from wellspring.config import ConfigStore
from wellspring.storage import DraftStore


@pytest.fixture(autouse=True)
def isolate_app_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """UI tests must not read or migrate real user configuration or drafts."""
    monkeypatch.setattr("wellspring.config.default_skill_directories", lambda: ())
    monkeypatch.setattr("wellspring.app.ConfigStore", partial(ConfigStore, tmp_path / "settings.js"))
    monkeypatch.setattr("wellspring.app.DraftStore", partial(DraftStore, tmp_path / "draft.json"))
