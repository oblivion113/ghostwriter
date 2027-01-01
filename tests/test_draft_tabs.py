from pathlib import Path

import pytest
from textual.widgets import Button, TextArea
from textual.widgets.text_area import Selection

from wellspring.app import WellspringApp
from wellspring.draft_tabs import MAX_DRAFT_TABS, DraftTabItem
from wellspring.model import Draft


@pytest.mark.asyncio
async def test_tabs_reflow_preserving_title_text_selection_and_undo() -> None:
    app = WellspringApp()
    async with app.run_test(size=(195, 54)) as pilot:
        editor = app.query_one("#prompt-editor", TextArea)
        await pilot.press("a", "b", "c")
        assert app.query_one("#draft-tab-1", Button).label.plain == "1  abc"
        assert not app.query("#tab-options")
        item1 = app.query_one("#draft-tab-item-1", DraftTabItem)
        menu1 = app.query_one("#draft-tab-menu-1", Button)
        assert item1.size.height == 3
        assert menu1.region.right == item1.region.right
        assert app.query_one("#draft-tabs").region.right <= editor.region.x
        assert app.query_one("#side-pane").size.width >= 65
        assert app.query_one("#session-banner").display
        assert (
            app.query_one("#folder-row").region.bottom < app.query_one("#session-banner").region.y
        )
        editor.selection = Selection((0, 1), (0, 3))
        await pilot.click("#new-draft")
        assert editor.text == "" and not app.draft.attachments
        await pilot.press("x", "ctrl+t", "t", "w", "o", "enter")
        assert app.query_one("#draft-tab-2", Button).label.plain == "2  two"
        await pilot.resize_terminal(100, 54)
        await pilot.pause()
        assert app.screen.has_class("stacked")
        assert not app.query_one("#session-banner").display
        tabs = app.query_one("#draft-tabs").region
        assert tabs.y == app.query_one("#prompt-header").region.bottom + 1
        assert tabs.bottom <= editor.region.y
        assert app.query_one("#draft-tab-item-2", DraftTabItem).size.width >= 14
        assert app.query_one("#draft-tab-2", Button).label.plain == "2  two"
        assert app.query_one("#new-draft").region.right <= editor.region.right
        assert (
            app.query_one("#preview-message").region.bottom
            <= app.query_one("#side-pane").region.bottom
        )
        await pilot.click("#draft-tab-1")
        assert editor.text == "abc" and editor.selected_text == "bc"
        await pilot.press("ctrl+z")
        assert editor.text == ""
        await pilot.press("ctrl+pagedown")
        assert editor.text == "x"

    restored = WellspringApp()
    assert restored.workspace.active == 1
    assert restored.draft.title == "two" and restored.draft.text == "x"
    assert restored.workspace.drafts[0].text == ""


@pytest.mark.asyncio
async def test_tab_limit_and_overflow_keep_current_and_controls_visible() -> None:
    app = WellspringApp()
    app.workspace.drafts = [Draft(text=f"Page {i}") for i in range(MAX_DRAFT_TABS - 1)]
    app.workspace.active = MAX_DRAFT_TABS - 2
    async with app.run_test(size=(80, 24)) as pilot:
        for size in [(80, 24), (150, 32)]:
            await pilot.resize_terminal(*size)
            await pilot.pause()
            tabs = app.query_one("#draft-tabs").region
            active = app.query_one(".draft-tab-item.current").region
            tools = app.query_one("#tab-tools").region
            assert active in tabs and tools in tabs
            assert not tools.overlaps(active)

        # Adding one more reaches the upper limit and disables the new-draft button.
        await pilot.click("#new-draft")
        assert len(app.workspace.drafts) == MAX_DRAFT_TABS
        assert app.query_one("#prompt-editor").text == ""
        assert app.query_one("#new-draft", Button).disabled

        # Further Ctrl+N attempts cannot exceed the limit.
        await pilot.press("ctrl+n")
        assert len(app.workspace.drafts) == MAX_DRAFT_TABS


@pytest.mark.asyncio
async def test_per_tab_menu_renames_and_deletes_without_duplicate_and_confirms_nonempty(
    tmp_path: Path,
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_text("First")
    second.write_text("Second")
    app = WellspringApp(initial_paths=[first, second])
    async with app.run_test(size=(150, 42)) as pilot:
        app.query_one("#attachments").move_cursor(row=1)
        await pilot.pause()
        assert app.query_one("#text-preview").text == "Second"

        # Open a second draft, then rename the inactive first draft via its own … button.
        await pilot.click("#new-draft")
        await pilot.press("b", "o", "d", "y")
        assert app.workspace.active == 1

        await pilot.click("#draft-tab-menu-1")
        assert not app.screen.query("#duplicate-draft")
        assert app.screen.query_one("#draft-title").region.height == 3
        assert app.screen.query_one("#save-title").has_class("primary-action")
        for selector in ("#close-draft", "#cancel-tab"):
            assert app.screen.query_one(selector).styles.background.is_transparent
        await pilot.press("O", "n", "e", "enter")
        assert app.workspace.drafts[0].title == "One"
        assert app.query_one("#draft-tab-1", Button).label.plain == "1  One"
        assert app.workspace.active == 1

        # Deleting a non-empty tab via its … button requires confirmation.
        await pilot.click("#draft-tab-menu-2")
        await pilot.click("#close-draft")
        assert len(app.workspace.drafts) == 2
        await pilot.press("escape")
        assert len(app.workspace.drafts) == 2

        await pilot.click("#draft-tab-menu-2")
        await pilot.click("#close-draft")
        await pilot.pause(0.25)
        await pilot.click("#close-draft")
        assert len(app.workspace.drafts) == 1
        assert app.workspace.active == 0
        assert len(app.draft.attachments) == 2
        assert app.query_one("#text-preview").text == "Second"

        # Deleting the last non-empty tab resets to a clean draft without deleting source files.
        await pilot.press("ctrl+t")
        await pilot.click("#close-draft")
        await pilot.pause(0.25)
        await pilot.click("#close-draft")
        assert len(app.workspace.drafts) == 1
        assert app.query_one("#prompt-editor").text == ""
        assert not app.query_one("#text-preview").display
        assert first.read_text() == "First" and second.read_text() == "Second"


@pytest.mark.asyncio
async def test_standalone_wave_stays_compact_and_follows_theme() -> None:
    app = WellspringApp()
    async with app.run_test(size=(180, 54)) as pilot:
        icon = app.query_one("#session-mark")
        wave = icon.render()
        assert len(wave.plain.splitlines()) == 3
        assert icon.size.width == 9
        assert set(wave.plain) <= set(" ▀▄█\n")
        app.theme = "sumi-jade"
        await pilot.pause()
        assert icon.render().plain == wave.plain
        assert icon.render().spans != wave.spans
        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        assert icon.render().plain == wave.plain
        assert icon.size.width == 9
        assert app.query_one("#session-mode").region.y == app.query_one("#session-keys").region.y


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "caller, label", [("pi", "Pi CLI"), ("agy", "Antigravity CLI"), ("claude", "Claude Code")]
)
async def test_cli_only_returns_active_tab_and_never_saves_temporary_tabs(
    tmp_path: Path, caller: str, label: str
) -> None:
    path = tmp_path / "prompt.txt"
    path.write_text("original")
    app = WellspringApp(edit_path=path, edit_caller=caller)
    app.store.save(Draft(text="standalone"))
    before = app.store.path.read_bytes()
    async with app.run_test(size=(180, 48)) as pilot:
        await pilot.pause()
        banner = app.query_one("#session-banner")
        assert banner.display
        assert app.query_one("#session-name").render().plain == label
        assert "\n" not in app.query_one("#session-keys").render().plain
        icon = app.query_one("#session-mark")
        mark = icon.render()
        if caller == "agy":
            assert icon.size.width == 8
            assert len(mark.plain.splitlines()) == 3
            assert len({span.style for span in mark.spans}) >= 6
        elif caller == "claude":
            assert mark.plain.splitlines() == [" █▜███▜▌ ", "▀██████▛▘", " ▘▘   ▘▘ "]
        else:
            assert mark.plain == "▀▀█ \n█▀ █"

        await pilot.resize_terminal(110, 35)
        await pilot.pause()
        assert icon.render().plain == mark.plain
        assert len(mark.plain.splitlines()) <= icon.size.height
        assert icon.region.right < app.query_one("#session-name").region.x
        assert app.query_one("#session-mode").region.y == app.query_one("#session-keys").region.y

        await pilot.resize_terminal(100, 54)
        await pilot.pause()
        assert app.screen.has_class("stacked")
        assert not banner.display

        await pilot.press("ctrl+n", "a", "b")
        assert path.read_text() == "original"
        await pilot.press("ctrl+enter")
    assert path.read_text() == "ab"
    assert app.store.path.read_bytes() == before
