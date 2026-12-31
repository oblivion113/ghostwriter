from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from textual.widgets import Checkbox

from ghostwriter.app import GhostwriterApp
from ghostwriter.integration_screens import IntegrationsScreen
from ghostwriter.integrations import (
    AntigravityIntegration,
    ClaudeCodeIntegration,
    HarnessStatus,
    PiIntegration,
)


def test_pi_installs_only_the_prompt_extension(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = tmp_path / ".zshrc"
    agent_dir = tmp_path / "pi-agent"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent_dir))
    agent_dir.mkdir()
    settings = agent_dir / "settings.json"
    original = '{"externalEditor": "code --wait"}'
    settings.write_text(original)
    integration = PiIntegration(profile_path=profile)
    extension = agent_dir / "extensions/ghostwriter-prompt.ts"
    assert integration.detect().detected and not integration.detect().configured

    assert str(extension) in integration.configure()
    integration.configure()
    assert integration.detect().configured
    assert '"app.editor.external"' in extension.read_text()
    assert not profile.exists()
    assert settings.read_text() == original

    integration.unconfigure()
    assert not integration.detect().configured
    assert not extension.exists()
    assert settings.read_text() == original


@pytest.mark.parametrize("action", ["configure", "unconfigure"])
def test_pi_removes_only_the_legacy_wrapper(tmp_path: Path, action: str) -> None:
    profile = tmp_path / ".zshrc"
    target = tmp_path / "dotfiles"
    profile.symlink_to(target)
    before = 'export EDITOR="nvim"\n\n'
    after = 'alias p="pi"\n'
    wrapper = (
        '# >>> ghostwriter pi >>>\npi() {\n'
        '  VISUAL="ghostwriter-pi" EDITOR="ghostwriter-pi" command pi "$@"\n'
        '}\n# <<< ghostwriter pi <<<\n'
    )
    target.write_text(before + wrapper + after)
    integration = PiIntegration(profile_path=profile, agent_dir=tmp_path)
    assert not integration.detect().configured
    assert str(profile) in integration.detect().detail
    getattr(integration, action)()
    assert profile.is_symlink()
    assert target.read_text() == before + after
    assert integration.detect().configured == (action == "configure")


def test_pi_leaves_foreign_extension_untouched(tmp_path: Path) -> None:
    extension = tmp_path / "extensions/ghostwriter-prompt.ts"
    extension.parent.mkdir()
    extension.write_text("// local extension\n")
    integration = PiIntegration(profile_path=tmp_path / "config.fish", agent_dir=tmp_path)
    assert not integration.detect().configured
    with pytest.raises(FileExistsError):
        integration.configure()
    integration.unconfigure()
    assert extension.read_text() == "// local extension\n"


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


def test_claude_integration_round_trip_preserves_other_settings_and_symlink(
    tmp_path: Path,
) -> None:
    target = tmp_path / "dotfiles.json"
    original = {"theme": "dark", "env": {"FOO": "1"}}
    target.write_text(json.dumps(original), encoding="utf-8")
    settings_path = tmp_path / ".claude" / "settings.json"
    settings_path.parent.mkdir()
    settings_path.symlink_to(target)
    integration = ClaudeCodeIntegration(settings_path=settings_path)
    assert integration.detect().configured is False

    integration.configure()
    integration.configure()

    assert json.loads(target.read_text(encoding="utf-8")) == {
        "theme": "dark",
        "env": {"FOO": "1", "VISUAL": "ghostwriter-claude"},
    }
    assert integration.detect().configured is True

    integration.unconfigure()
    assert settings_path.is_symlink()
    assert json.loads(target.read_text(encoding="utf-8")) == original


def test_claude_integration_starts_from_missing_settings(tmp_path: Path) -> None:
    settings_path = tmp_path / ".claude" / "settings.json"
    integration = ClaudeCodeIntegration(settings_path=settings_path)

    integration.configure()
    assert json.loads(settings_path.read_text(encoding="utf-8")) == {
        "env": {"VISUAL": "ghostwriter-claude"}
    }
    integration.unconfigure()
    assert json.loads(settings_path.read_text(encoding="utf-8")) == {}


@pytest.mark.parametrize("content", ["{not-json", '{"env": []}', '{"env": {"VISUAL": "nvim"}}'])
def test_claude_integration_leaves_unmanaged_settings_untouched(
    tmp_path: Path, content: str
) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(content, encoding="utf-8")
    integration = ClaudeCodeIntegration(settings_path=settings_path)

    assert integration.detect().configured is False
    if "nvim" in content:
        assert "untouched" in integration.unconfigure()
    else:
        with pytest.raises((TypeError, ValueError)):
            integration.configure()
    assert settings_path.read_text(encoding="utf-8") == content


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
    pi = FakeIntegration("pi", "Pi (Ctrl+G)", "Pi summary", detected=True, configured=True)
    agy = FakeIntegration(
        "antigravity", "Antigravity CLI", "Agy summary", detected=True, configured=False
    )
    missing = FakeIntegration(
        "other", "Other CLI", "Other summary", detected=False, configured=False
    )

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
