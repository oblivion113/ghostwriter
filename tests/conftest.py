from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest

from ghostwriter.config import ConfigStore
from ghostwriter.pi import PiBridgeClient
from ghostwriter.storage import DraftStore


@pytest.fixture(autouse=True)
def isolate_app_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """UI tests must not migrate real configuration or discover live Pi sessions."""
    monkeypatch.setattr("ghostwriter.config.default_skill_directories", lambda: ())
    monkeypatch.setattr("ghostwriter.app.ConfigStore", partial(ConfigStore, tmp_path / "settings.js"))
    monkeypatch.setattr("ghostwriter.app.DraftStore", partial(DraftStore, tmp_path / "draft.json"))
    monkeypatch.setattr(
        "ghostwriter.app.PiBridgeClient", partial(PiBridgeClient, runtime_dir=tmp_path / "pi-run"),
    )
