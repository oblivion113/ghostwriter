from __future__ import annotations

from dataclasses import replace

import pytest
from textual.widgets import Input

from ghostwriter.app import GhostwriterApp
from ghostwriter.rewrite.settings import ApiSettingsScreen
from ghostwriter.settings_screens import SettingsMenu


async def open_api_settings(pilot) -> None:
    await pilot.press("f2", "a", "p", "i", "enter")
    await pilot.pause()


@pytest.mark.asyncio
async def test_api_settings_save_masked_key_and_preserve_other_edits() -> None:
    app = GhostwriterApp()
    async with app.run_test(size=(80, 28)) as pilot:
        await open_api_settings(pilot)
        screen = app.screen
        assert isinstance(screen, ApiSettingsScreen)
        key = screen.query_one("#api-key", Input)
        assert key.password
        assert app.focused is key
        key.value = "test-key"
        screen.query_one("#api-base-url", Input).value = "https://example.com/v1"
        screen.query_one("#api-model", Input).value = "example-model"
        current = app.config_store.reload()
        app.config_store.save(replace(
            current, rewrite=replace(current.rewrite, instructions="Edited in another window"),
        ))
        await pilot.press("ctrl+enter")
        await pilot.pause()
        assert isinstance(app.screen, SettingsMenu)
        saved = app.config_store.reload()
        assert saved.rewrite.api.api_key == "test-key"
        assert saved.rewrite.api.base_url == "https://example.com/v1"
        assert saved.rewrite.api.model == "example-model"
        assert saved.rewrite.instructions == "Edited in another window"
        assert app.rewrite_defaults.api == saved.rewrite.api
        assert app.config_store.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_api_settings_can_clear_key_and_use_namespaced_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GHOSTWRITER_API_KEY", "environment-secret")
    app = GhostwriterApp()
    app._save_api_settings(replace(app.config.rewrite.api, api_key="saved-key"))
    async with app.run_test(size=(80, 28)) as pilot:
        await open_api_settings(pilot)
        app.screen.query_one("#api-key", Input).value = ""
        await pilot.press("ctrl+enter")
        await pilot.pause()
        saved = app.config_store.reload()
        assert saved.rewrite.api.api_key == ""
        assert saved.rewrite.api.api_key_env == "GHOSTWRITER_API_KEY"
        assert "environment-secret" not in app.config_store.path.read_text()


@pytest.mark.asyncio
async def test_invalid_api_settings_stay_open_and_cancel_preserves_config() -> None:
    app = GhostwriterApp()
    original = app.config_store.path.read_text()
    async with app.run_test(size=(80, 28)) as pilot:
        await open_api_settings(pilot)
        app.screen.query_one("#api-model", Input).value = ""
        await pilot.press("ctrl+enter")
        await pilot.pause()
        assert isinstance(app.screen, ApiSettingsScreen)
        assert app.config_store.path.read_text() == original
        await pilot.click("#settings-back")
        await pilot.pause()
        assert isinstance(app.screen, SettingsMenu)
        assert app.config_store.path.read_text() == original


@pytest.mark.asyncio
async def test_save_failure_keeps_api_form_and_key_for_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    app = GhostwriterApp()

    def fail_save(config) -> None:
        raise PermissionError("Read-only file")

    async with app.run_test(size=(80, 28)) as pilot:
        await open_api_settings(pilot)
        monkeypatch.setattr(app.config_store, "update", fail_save)
        app.screen.query_one("#api-key", Input).value = "test-key"
        await pilot.press("ctrl+enter")
        await pilot.pause()
        assert isinstance(app.screen, ApiSettingsScreen)
        assert app.screen.query_one("#api-key", Input).value == "test-key"
        assert app.config.rewrite.api.api_key == ""
