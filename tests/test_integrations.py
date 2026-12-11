from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from textual.widgets import Checkbox

from ghostwriter.app import GhostwriterApp
from ghostwriter.integration_screens import IntegrationsScreen
from ghostwriter.integrations import (
    AntigravityIntegration,
    HarnessStatus,
    PiIntegration,
)


def test_antigravity_integration_detects_configures_and_unconfigures_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings_path = tmp_path / "antigravity-cli" / "settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(
        json.dumps({"theme": "dark", "model": "pro"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "ghostwriter.integrations.shutil.which",
        lambda name: "/usr/local/bin/agy" if name == "agy" else None,
    )

    integration = AntigravityIntegration(settings_path=settings_path)
    before = integration.detect()
    assert before.detected is True
    assert before.configured is False

    message = integration.configure()
    assert "ghostwriter-agy" in message
    saved = json.loads(settings_path.read_text(encoding="utf-8"))
    assert saved == {"theme": "dark", "model": "pro", "editor": "ghostwriter-agy"}
    assert settings_path.stat().st_mode & 0o777 == 0o600
    assert integration.detect().configured is True

    integration.unconfigure()
    after = json.loads(settings_path.read_text(encoding="utf-8"))
    assert after == {"theme": "dark", "model": "pro"}
    assert integration.detect().configured is False


def test_antigravity_unconfigure_leaves_other_editor_untouched(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps({"editor": "nvim"}), encoding="utf-8")
    integration = AntigravityIntegration(settings_path=settings_path)

    message = integration.unconfigure()

    assert "untouched" in message
    assert json.loads(settings_path.read_text(encoding="utf-8")) == {"editor": "nvim"}


def test_antigravity_configure_rejects_corrupt_settings_without_overwriting(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text("{not-json", encoding="utf-8")
    integration = AntigravityIntegration(settings_path=settings_path)

    with pytest.raises(ValueError, match="Invalid JSON"):
        integration.configure()
    assert settings_path.read_text(encoding="utf-8") == "{not-json"


def test_pi_integration_detects_and_runs_install_remove(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "repo"
    (repo / "extensions").mkdir(parents=True)
    (repo / "extensions" / "ghostwriter.ts").write_text("// ext", encoding="utf-8")
    agent_dir = tmp_path / "pi-agent"
    agent_dir.mkdir()
    monkeypatch.setattr(
        "ghostwriter.integrations.shutil.which",
        lambda name: "/usr/local/bin/pi" if name == "pi" else None,
    )

    commands: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        if cmd[1] == "install":
            (agent_dir / "settings.json").write_text(
                json.dumps({"packages": [str(repo.resolve())]}),
                encoding="utf-8",
            )
        elif cmd[1] == "remove":
            (agent_dir / "settings.json").write_text(
                json.dumps({"packages": []}),
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("ghostwriter.integrations.subprocess.run", fake_run)

    integration = PiIntegration(repo_root=repo, agent_dir=agent_dir)
    assert integration.detect().detected is True
    assert integration.detect().configured is False

    integration.configure()
    assert commands[-1] == ["/usr/local/bin/pi", "install", str(repo.resolve())]
    assert integration.detect().configured is True

    integration.unconfigure()
    assert commands[-1] == ["/usr/local/bin/pi", "remove", str(repo.resolve())]
    assert integration.detect().configured is False


@dataclass
class FakeIntegration:
    id: str
    name: str
    summary: str
    detected: bool
    configured: bool
    actions: list[str] = field(default_factory=list)

    def detect(self) -> HarnessStatus:
        return HarnessStatus(
            id=self.id,
            name=self.name,
            detected=self.detected,
            configured=self.configured,
            summary=self.summary,
            detail=f"Fake {self.id}",
        )

    def configure(self) -> str:
        self.configured = True
        self.actions.append("configure")
        return f"Configured {self.name}"

    def unconfigure(self) -> str:
        self.configured = False
        self.actions.append("unconfigure")
        return f"Removed {self.name}"


@pytest.mark.asyncio
async def test_settings_integrations_dialog_is_strictly_opt_in() -> None:
    pi = FakeIntegration("pi", "Pi", "Pi summary", detected=True, configured=True)
    agy = FakeIntegration("antigravity", "Antigravity CLI", "Agy summary", detected=True, configured=False)
    missing = FakeIntegration("other", "Other CLI", "Other summary", detected=False, configured=False)

    app = GhostwriterApp(integrations=(pi, agy, missing))

    async with app.run_test(size=(120, 40)) as pilot:
        commands = {cmd.title: cmd for cmd in app.get_system_commands(app.screen)}
        assert "Configure integrations" in commands

        await pilot.press("f2")
        settings = app.screen
        await pilot.press("i", "n", "t", "e", "g", "enter")
        await pilot.pause()
        assert isinstance(app.screen, IntegrationsScreen)

        pi_box = app.screen.query_one("#integration-pi", Checkbox)
        agy_box = app.screen.query_one("#integration-antigravity", Checkbox)
        missing_box = app.screen.query_one("#integration-other", Checkbox)

        assert pi_box.value is True and not pi_box.disabled
        assert agy_box.value is False and not agy_box.disabled
        assert missing_box.value is False and missing_box.disabled

        # Toggle Antigravity ON and Pi OFF, then Apply.
        agy_box.value = True
        pi_box.value = False
        await pilot.click("#integrations-apply")
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert app.screen is settings
        assert agy.actions == ["configure"]
        assert pi.actions == ["unconfigure"]
        assert missing.actions == []
