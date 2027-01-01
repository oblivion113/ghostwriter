from __future__ import annotations

from pathlib import Path

import pytest

from wellspring.app import WellspringApp
from wellspring.config import RewriteApiConfig, RewriteConfig
from wellspring.model import Draft
from wellspring.rewrite.screens import RewriteConfigScreen
from wellspring.rewrite.service import RewriteOptions
from wellspring.storage import DraftStore


@pytest.mark.asyncio
async def test_rewrite_config_keeps_compact_run_control_visible(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="Rewrite me")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(80, 28)) as pilot:
        results: list[RewriteOptions | None] = []
        screen = RewriteConfigScreen(RewriteOptions(translate=True, tidy=True))
        app.push_screen(screen, callback=results.append)
        await pilot.pause()

        assert screen.query_one("#rewrite-translate").size.height == 1
        assert screen.query_one("#rewrite-tidy").size.height == 1
        assert screen.query_one("#rewrite-source").size.height == 1
        assert screen.query_one("#rewrite-target").size.height == 1
        assert screen.query_one("#rewrite-model").size.height == 1
        assert screen.query_one("#rewrite-start").region.height == 1
        assert screen.query_one("#rewrite-start").region.y < screen.size.height
        # Ensure obsidian-ink's ANSI theme does not leak ansi_default onto Checkbox boxes.
        btn_style = screen.query_one("#rewrite-translate").get_component_rich_style(
            "toggle--button"
        )
        assert btn_style.bgcolor is not None and btn_style.bgcolor.name != "default"

        screen._start()
        await pilot.pause()

        assert results and results[0] is not None
        assert results[0].translate and results[0].tidy


@pytest.mark.asyncio
async def test_rewrite_config_selects_language_and_uses_configured_api(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="Rewrite me")
    app.store = DraftStore(tmp_path / "draft.json")
    config = RewriteConfig(
        api=RewriteApiConfig(model="custom-model", api_key_env="CUSTOM_KEY"),
        system_prompt="Custom transformation instructions",
        target_languages=("English", "French"),
    )

    async with app.run_test(size=(80, 28)) as pilot:
        results: list[RewriteOptions | None] = []
        screen = RewriteConfigScreen(RewriteOptions(), config)
        app.push_screen(screen, callback=results.append)
        await pilot.pause()
        screen.query_one("#rewrite-target").value = "French"
        assert "custom-model" in str(screen.query_one("#rewrite-model").render())
        screen._start()
        await pilot.pause()

        assert results[0] is not None
        assert results[0].target_language == "French"
        assert results[0].api == config.api
        assert results[0].system_prompt == config.system_prompt


@pytest.mark.asyncio
async def test_rewrite_config_leaves_settings_in_main_window(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="Rewrite me")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(88, 30)) as pilot:
        screen = RewriteConfigScreen(RewriteOptions())
        app.push_screen(screen)
        await pilot.pause()

        assert not screen.query("#rewrite-open-config")
        assert not screen.query("#rewrite-reload-config")
        assert "Settings" in str(screen.query_one(".dialog-help").render())
