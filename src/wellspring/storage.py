from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_cache_path, user_state_path

from .model import Draft


def clear_legacy_image_cache(directory: Path | None = None) -> None:
    """Remove image copies created by draft schema versions before version 3."""
    cache_directory = directory or user_cache_path("wellspring") / "images"
    shutil.rmtree(cache_directory, ignore_errors=True)


@dataclass(slots=True)
class DraftWorkspace:
    drafts: list[Draft]
    active: int = 0


class DraftStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or user_state_path("wellspring") / "draft.json"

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
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_suffix(f".tmp-{os.getpid()}")
        temporary.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)
