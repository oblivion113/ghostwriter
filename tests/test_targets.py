from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from textual.widgets import Select

from ghostwriter.app import GhostwriterApp
from ghostwriter.model import Draft
from ghostwriter.targets import Skill, Target


@dataclass
class ExampleTarget:
    selection_id: str
    integration_name: str
    summary: str
    cwd: Path
    skills: tuple[Skill, ...] = ()
    received: list[dict] = field(default_factory=list)

    def serialize(self, draft: Draft) -> str:
        return f"{self.integration_name}: {draft.text}"

    async def inject(self, *, text: str, draft_id: str, revision: int) -> dict:
        self.received.append({"text": text, "draft_id": draft_id, "revision": revision})
        return {"ok": True}


@dataclass
class ExampleProvider:
    target: ExampleTarget

    def discover_targets(self) -> list[Target]:
        return [self.target]


@pytest.mark.asyncio
async def test_multiple_integrations_use_selected_target_transport(tmp_path: Path) -> None:
    first = ExampleTarget("first:session", "First", "First · session", tmp_path / "first")
    second = ExampleTarget(
        "second:session", "Second", "Second · session", tmp_path / "second",
        skills=(Skill("review", "Review code"),),
    )
    app = GhostwriterApp(target_providers=[ExampleProvider(first), ExampleProvider(second)])
    app.draft = Draft(text="Draft")

    async with app.run_test() as pilot:
        selector = app.query_one("#target", Select)
        assert len(app.targets) == 2
        selector.value = second.selection_id
        await pilot.pause()
        assert app._selected_target() is second
        assert app._project_root() == second.cwd
        assert app._selected_target().skills[0].token == "/skill:review"
        app.action_refresh_targets()
        assert selector.value == second.selection_id
        app.action_inject()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert first.received == []
        assert second.received[0]["text"] == "Second: Draft"
        assert second.received[0]["revision"] == 1


@pytest.mark.asyncio
async def test_one_broken_integration_does_not_hide_other_targets(tmp_path: Path) -> None:
    class BrokenProvider:
        def discover_targets(self) -> list[Target]:
            raise OSError("Unavailable")

    target = ExampleTarget("working:session", "Working", "Working · session", tmp_path)
    app = GhostwriterApp(target_providers=[BrokenProvider(), ExampleProvider(target)])
    async with app.run_test():
        assert app._selected_target() is target


@pytest.mark.asyncio
async def test_editor_can_run_without_any_delivery_integration() -> None:
    app = GhostwriterApp(target_providers=[])
    async with app.run_test():
        assert app.targets == {}
        assert app.query_one("#target", Select).disabled
