from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from textual import events
from textual._cells import cell_len
from textual.containers import VerticalScroll
from textual.widgets import Input, OptionList, Static

from wellspring.app import WellspringApp
from wellspring.config import ConfigStore, PromptTemplateConfig, WellspringConfig
from wellspring.model import Draft
from wellspring.prompt_screens import PromptTemplateScreen
from wellspring.settings_screens import KeymapScreen, SettingsMenu
from wellspring.storage import DraftStore
from wellspring.themes import get_palette


@pytest.mark.asyncio
async def test_adding_file_inserts_marker_at_cursor(tmp_path: Path) -> None:
    source = tmp_path / "context.md"
    source.write_text("context", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="before after")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.cursor_location = (0, 6)
        app._add_attachment(source)
        await pilot.pause()

        attachment = app.draft.attachments[0]
        assert attachment.editor_token in editor.text
        assert editor.text.startswith("before")
        rendered_line = editor.get_line(0)
        attachment_spans = [
            span
            for span in rendered_line.spans
            if rendered_line.plain[span.start : span.end] == attachment.editor_token
        ]
        assert attachment_spans
        assert attachment_spans[0].style.bold
        assert attachment_spans[0].style.color is not None

        editor.cursor_location = (0, 0)
        active_line = editor.render_line(0)
        assert any(
            attachment.editor_token in segment.text
            and segment.style is not None
            and segment.style.color == attachment_spans[0].style.color
            for segment in active_line
        )


@pytest.mark.asyncio
async def test_pasting_file_path_inserts_literal_text_without_attaching(tmp_path: Path) -> None:
    source = tmp_path / "context notes.md"
    source.write_text("context", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="Review: ")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        editor = app.query_one("#prompt-editor")
        editor.cursor_location = (0, len(editor.text))
        app.post_message(events.Paste(str(source)))
        await pilot.pause()

        assert app.draft.attachments == []
        assert editor.text == f"Review: {source}"


@pytest.mark.asyncio
async def test_plain_paste_is_inserted_once(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app.post_message(events.Paste("Audio transcription"))
        await pilot.pause()

        assert app.query_one("#prompt-editor").text == "Audio transcription"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "这是一段很长的语音输入，应该完整保留。" * 5_000,
        "Long dictation with spaces. " * 4_000,
        "x" * 100_000,
        "Multiple lines of dictated text.\n" * 2_000,
    ],
    ids=["cjk-90k", "english-112k", "single-word-100k", "multiline-2000"],
)
async def test_large_dictation_paste_survives_edit_and_resize(
    tmp_path: Path, text: str,
) -> None:
    app = WellspringApp(config_store=ConfigStore(tmp_path / "config.json"))
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app.post_message(events.Paste(text))
        await pilot.pause()
        editor = app.query_one("#prompt-editor")
        assert editor.text == text
        await pilot.press("enter")
        assert editor.text == text + "\n"
        await pilot.resize_terminal(80, 28)
        assert editor.text == text + "\n"
    assert app.store.load().text == text + "\n"


@pytest.mark.asyncio
async def test_select_all_delete_removes_input_and_references_but_not_files(tmp_path: Path) -> None:
    source = tmp_path / "context.txt"
    source.write_text("Keep this file")
    app = WellspringApp(config_store=ConfigStore(tmp_path / "config.json"))
    app.draft = Draft(text="Clear me")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(80, 28)) as pilot:
        app._add_attachment(source)
        await pilot.pause()
        await pilot.click("#select-all")
        await pilot.click("#delete")
        await pilot.pause()
        assert app.query_one("#prompt-editor").text == ""
        assert app.draft.attachments == []
        assert app.query_one("#attachments").row_count == 0
        assert app.selected_attachment_id is None
        assert app.store.load().text == ""
        assert app.store.load().attachments == []
        assert source.read_text() == "Keep this file"
        assert app.focused is app.query_one("#prompt-editor")


@pytest.mark.asyncio
async def test_unsaved_prompt_is_persisted_on_unmount(tmp_path: Path) -> None:
    store = DraftStore(tmp_path / "draft.json")
    app = WellspringApp()
    app.draft = Draft(text="before")
    app.store = store

    async with app.run_test(size=(120, 40)):
        app.query_one("#prompt-editor").load_text("edited without saving")

    assert store.load().text == "edited without saving"


@pytest.mark.asyncio
async def test_deleting_last_marker_removes_unreferenced_attachment(tmp_path: Path) -> None:
    source = tmp_path / "context.md"
    source.write_text("context", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="Review: ")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._add_attachment(source)
        editor = app.query_one("#prompt-editor")
        editor.load_text("Review: ")
        await pilot.pause()

        assert app.draft.attachments == []
        assert app.query_one("#attachments").row_count == 0


@pytest.mark.asyncio
async def test_removing_attachment_deletes_all_matching_markers(tmp_path: Path) -> None:
    source = tmp_path / "context.md"
    source.write_text("context", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._add_attachment(source)
        attachment = app.draft.attachments[0]
        editor = app.query_one("#prompt-editor")
        editor.load_text(f"Before {attachment.editor_token} and {attachment.editor_token} after")
        await pilot.pause()

        app.selected_attachment_id = attachment.id
        app._remove_selected_attachment()
        await pilot.pause()

        assert attachment.editor_token not in editor.text
        assert app.draft.attachments == []


@pytest.mark.asyncio
async def test_code_attachment_has_raw_text_preview(tmp_path: Path) -> None:
    source = tmp_path / "example.py"
    source.write_text("def answer():\n    return 42\n", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._add_attachment(source)
        app._show_attachment_preview(app.draft.attachments[0])
        await pilot.pause()

        preview = app.query_one("#text-preview")
        assert preview.display
        assert preview.text == "def answer():\n    return 42\n"


@pytest.mark.asyncio
async def test_image_attachments_report_unsupported_preview_when_selected(tmp_path: Path) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.jpg"
    first.write_bytes(b"\x89PNG\r\n\x1a\n")
    second.write_bytes(b"\xff\xd8\xff\xd9")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        app._add_paths((first, second))
        await pilot.pause()

        editor = app.query_one("#prompt-editor")
        before_text = editor.text
        table = app.query_one("#attachments")
        table.focus()
        await pilot.press("down")
        await pilot.pause()

        assert app.selected_attachment_id == app.draft.attachments[1].id
        assert app.query_one("#preview-path").render().plain == "second.jpg"
        assert app.query_one("#preview-message").display
        assert app.query_one("#preview-message").render().plain == "Image preview not supported"
        assert not app.query_one("#text-preview").display
        assert not app.query("#image-preview")
        assert editor.text == before_text


@pytest.mark.asyncio
async def test_prompt_tab_indents_by_two_spaces_without_losing_focus(tmp_path: Path) -> None:
    source = tmp_path / "notes.md"
    source.write_text("notes", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.focus()

        await pilot.press("tab")
        await pilot.pause()
        assert app.focused is editor
        assert editor.text == "  "

        await pilot.press("tab")
        await pilot.pause()
        assert app.focused is editor
        assert editor.text == "    "

        # When completions are visible, Tab still accepts the match and Escape dismisses it.
        editor.load_text("@not")
        editor.cursor_location = (0, 4)
        app._update_file_completions()
        await pilot.pause()
        assert app.query_one("#prompt-completions").display

        await pilot.press("escape")
        await pilot.pause()
        assert not app.query_one("#prompt-completions").display
        assert app.focused is editor

        app._update_file_completions()
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert editor.text == "@notes.md "
        assert app.focused is editor


@pytest.mark.asyncio
async def test_target_session_and_top_banner_are_absent(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert not app.query("#target, #target-row, #masthead, #brand-bar")
        assert app.query_one("#editor-pane").region.y == 0
        assert app.query_one("#deliver").label.plain == "Copy"


@pytest.mark.asyncio
async def test_narrow_side_pane_scrolls_to_hidden_controls(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause()
        side_pane = app.query_one("#side-pane", VerticalScroll)

        assert app.screen.has_class("stacked")
        assert side_pane.max_scroll_y > 0
        actions = app.query_one("#actions")
        editor = app.query_one("#editor-pane")
        assert actions.region.bottom <= editor.region.bottom


@pytest.mark.asyncio
async def test_slash_completion_routes_to_skills_and_prompts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "review.md").write_text(
        "---\nname: review\ndescription: Review carefully\n---\nReview this.",
        encoding="utf-8",
    )
    skill_file = tmp_path / ".pi" / "skills" / "teaching" / "SKILL.md"
    skill_file.parent.mkdir(parents=True)
    skill_file.write_text(
        "---\nname: teaching\ndescription: Explains concepts for beginners.\n---\nBody",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    config_store = ConfigStore(tmp_path / "config.json")
    config_store.save(
        WellspringConfig(
            prompt_templates=PromptTemplateConfig(directory=prompts)
        )
    )
    app = WellspringApp(config_store=config_store)
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        editor = app.query_one("#prompt-editor")
        options = app.query_one("#prompt-completions")

        editor.focus()
        await pilot.press("/")
        await pilot.pause()
        assert [option.prompt.plain for option in options.options] == [
            "/skill:\nBrowse project and global Skills",
            "/prompt:\nBrowse Prompt templates",
        ]

        await pilot.press("s")
        await pilot.pause()
        assert options.option_count == 1
        assert options.options[0].prompt.plain.startswith("/skill:")
        await pilot.press("tab")
        await pilot.pause()
        assert editor.text == "/skill:"
        assert options.options[0].prompt.plain == (
            "/skill:teaching\nExplains concepts for beginners."
        )

        editor.load_text("/p")
        editor.cursor_location = (0, 2)
        app._update_completions()
        assert options.option_count == 1
        assert options.options[0].prompt.plain.startswith("/prompt:")
        assert app._handle_completion_key("tab")
        assert editor.text == "/prompt:"
        assert options.options[0].prompt.plain == "/prompt:review\nReview carefully"


@pytest.mark.asyncio
async def test_skill_completion_works_mid_prompt_and_styles_inserted_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, desc in (
        ("blueprint", "Explains why a codebase works well. Use for analysis."),
        ("teaching", "Explains concepts for beginners."),
    ):
        skill_file = tmp_path / ".agents" / "skills" / name / "SKILL.md"
        skill_file.parent.mkdir(parents=True)
        skill_file.write_text(
            f"---\nname: {name}\ndescription: {desc}\n---\nBody",
            encoding="utf-8",
        )
    monkeypatch.chdir(tmp_path)
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        editor = app.query_one("#prompt-editor")
        editor.load_text("Explain this first, then /skill:blue")
        editor.cursor_location = (0, len(editor.text))
        app._update_completions()

        options = app.query_one("#prompt-completions")
        assert options.display
        assert options.option_count == 1
        assert options.options[0].prompt.plain == (
            "/skill:blueprint\nExplains why a codebase works well. Use for analysis."
        )
        assert app._handle_completion_key("tab")
        await pilot.pause()

        assert editor.text == "Explain this first, then /skill:blueprint "
        rendered_line = editor.get_line(0)
        skill_spans = [
            span
            for span in rendered_line.spans
            if rendered_line.plain[span.start : span.end] == "/skill:blueprint"
        ]
        assert skill_spans
        assert skill_spans[0].style.bold
        assert skill_spans[0].style.color is not None


@pytest.mark.asyncio
async def test_prompt_template_completion_adds_reference_then_f3_expands_it(
    tmp_path: Path,
) -> None:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "review.md").write_text(
        "---\nname: review\ndescription: Review the selected area\n---\n"
        "First pass.\n\nSecond pass.",
        encoding="utf-8",
    )
    config_store = ConfigStore(tmp_path / "config.json")
    config_store.save(
        WellspringConfig(
            prompt_templates=PromptTemplateConfig(directory=prompts)
        )
    )
    app = WellspringApp(config_store=config_store)
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        editor = app.query_one("#prompt-editor")
        editor.load_text("Before /prompt:rev after")
        editor.cursor_location = (0, len("Before /prompt:rev"))
        app._update_completions()

        options = app.query_one("#prompt-completions")
        assert options.display
        assert options.option_count == 1
        assert options.options[0].prompt.plain == (
            "/prompt:review\nReview the selected area"
        )
        assert app._handle_completion_key("tab")
        await pilot.pause()

        assert editor.text == "Before /prompt:review after"
        rendered_line = editor.get_line(0)
        assert any(
            rendered_line.plain[span.start : span.end] == "/prompt:review"
            for span in rendered_line.spans
        )

        await pilot.press("f3")
        await pilot.pause()

        assert editor.text == "Before First pass.\n\nSecond pass. after"


@pytest.mark.asyncio
async def test_prompt_picker_inserts_and_expands_without_changing_slash_completion(
    tmp_path: Path,
) -> None:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "concise.md").write_text(
        "---\nname: concise\ndescription:\n---\nKeep the answer short.",
        encoding="utf-8",
    )
    (prompts / "review.md").write_text(
        "---\nname: review\ndescription: Review carefully\n---\nReview the implementation.",
        encoding="utf-8",
    )
    config_store = ConfigStore(tmp_path / "config.json")
    config_store.save(
        WellspringConfig(
            prompt_templates=PromptTemplateConfig(directory=prompts)
        )
    )
    app = WellspringApp(config_store=config_store)
    app.draft = Draft(text="Existing draft")
    app.store = DraftStore(tmp_path / "draft.json")
    opened: list[Path] = []
    app._open_prompt_template_directory = opened.append  # type: ignore[method-assign]

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        editor = app.query_one("#prompt-editor")
        editor.cursor_location = (0, len(editor.text))
        await pilot.click("#prompts")
        await pilot.pause()

        screen = app.screen
        assert isinstance(screen, PromptTemplateScreen)
        options = screen.query_one("#prompt-template-list")
        assert [option.prompt.plain for option in options.options] == [
            "concise\n ",
            "review\nReview carefully",
        ]
        name_span, description_span = options.options[1].prompt.spans
        assert name_span.style.bold
        assert not description_span.style.bold

        await pilot.click("#prompt-template-open-folder")
        await pilot.pause()
        assert opened == [prompts]
        assert app.screen is screen

        actions = [
            screen.query_one(f"#prompt-template-{name}")
            for name in ("insert", "expand", "open-folder")
        ]
        assert len({button.region.y for button in actions}) == 1
        assert not screen.query("#prompt-template-replace")
        assert not screen.query("#prompt-template-refresh")

        options.highlighted = 1
        await pilot.click("#prompt-template-insert")
        await pilot.pause()
        assert editor.text == "Existing draft /prompt:review "

        await pilot.click("#prompts")
        await pilot.pause()
        await pilot.click("#prompt-template-expand")
        await pilot.pause()
        assert editor.text == "Existing draft Review the implementation. "

        before_cancel = editor.text
        await pilot.click("#prompts")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert editor.text == before_cancel


@pytest.mark.asyncio
async def test_prompt_picker_has_a_safe_empty_state(tmp_path: Path) -> None:
    app = WellspringApp(config_store=ConfigStore(tmp_path / "config.json"))
    app.draft = Draft(text="Unchanged")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.click("#prompts")
        await pilot.pause()

        screen = app.screen
        assert isinstance(screen, PromptTemplateScreen)
        assert not screen.query_one("#prompt-template-list").display
        assert screen.query_one("#prompt-template-empty").display
        assert screen.query_one("#prompt-template-insert").disabled
        assert not screen.query("#prompt-template-replace")
        assert not screen.query("#prompt-template-refresh")

        await pilot.press("escape")
        await pilot.pause()
        assert app.query_one("#prompt-editor").text == "Unchanged"


@pytest.mark.asyncio
async def test_settings_refresh_updates_added_and_deleted_prompt_templates(
    tmp_path: Path,
) -> None:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    old_template = prompts / "old.md"
    old_template.write_text(
        "---\nname: old\ndescription: Old\n---\nOld body",
        encoding="utf-8",
    )
    config_store = ConfigStore(tmp_path / "config.json")
    config_store.save(
        WellspringConfig(
            prompt_templates=PromptTemplateConfig(directory=prompts)
        )
    )
    app = WellspringApp(config_store=config_store)
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        old_template.unlink()
        (prompts / "new.md").write_text(
            "---\nname: new\ndescription: New\n---\nNew body",
            encoding="utf-8",
        )

        commands = {command.title: command for command in app.get_system_commands(app.screen)}
        commands["Refresh"].callback()
        assert [template.name for template in app.prompt_templates] == ["new"]

        await pilot.click("#prompts")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, PromptTemplateScreen)
        options = screen.query_one("#prompt-template-list")
        assert [option.id for option in options.options] == ["new"]


@pytest.mark.asyncio
async def test_prompt_refresh_discovers_templates_created_after_launch(
    tmp_path: Path,
) -> None:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    config_store = ConfigStore(tmp_path / "config.json")
    config_store.save(
        WellspringConfig(
            prompt_templates=PromptTemplateConfig(directory=prompts)
        )
    )
    app = WellspringApp(config_store=config_store)
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)):
        assert app.prompt_templates == []
        (prompts / "new.md").write_text(
            "---\nname: new\ndescription: New Prompt\n---\nNew prompt",
            encoding="utf-8",
        )

        app.action_refresh_workspace()

        assert [template.name for template in app.prompt_templates] == ["new"]


@pytest.mark.asyncio
async def test_at_completion_attaches_project_file_with_relative_marker(tmp_path: Path) -> None:
    source = tmp_path / "src" / "context.md"
    source.parent.mkdir()
    source.write_text("context", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.load_text("Review @cont")
        editor.cursor_location = (0, len(editor.text))
        app._update_file_completions()

        assert app.query_one("#prompt-completions").display
        assert app._handle_completion_key("tab")
        await pilot.pause()

        assert editor.text == "Review @src/context.md "
        assert app.draft.attachments[0].source == source.resolve()
        assert app.query_one("#attachments").row_count == 1


@pytest.mark.asyncio
async def test_same_filename_in_different_project_folders_stays_unambiguous(
    tmp_path: Path,
) -> None:
    first = tmp_path / "one" / "context.md"
    second = tmp_path / "two" / "context.md"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_text("first", encoding="utf-8")
    second.write_text("second", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)):
        app._project_root = lambda: tmp_path
        app._add_attachment(first)
        app._add_attachment(second)

        assert [attachment.display_path for attachment in app.draft.attachments] == [
            "one/context.md",
            "two/context.md",
        ]
        assert "@one/context.md" in app.query_one("#prompt-editor").text
        assert "@two/context.md" in app.query_one("#prompt-editor").text


@pytest.mark.asyncio
async def test_second_at_completion_works_on_the_same_line(tmp_path: Path) -> None:
    first = tmp_path / "first-context.md"
    second = tmp_path / "second-context.md"
    first.write_text("first", encoding="utf-8")
    second.write_text("second", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        app._add_attachment(first)
        editor = app.query_one("#prompt-editor")
        editor.insert("and @second")
        app._update_file_completions()

        assert app.query_one("#prompt-completions").display
        assert app._handle_completion_key("tab")
        await pilot.pause()

        assert editor.text == "@first-context.md and @second-context.md "
        assert [attachment.source for attachment in app.draft.attachments] == [
            first.resolve(),
            second.resolve(),
        ]


@pytest.mark.asyncio
async def test_system_file_search_is_debounced_while_typing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def find_system(_root: Path, query: str, **_kwargs: object) -> list[object]:
        calls.append(query)
        return []

    monkeypatch.setattr("wellspring.app.SYSTEM_COMPLETION_DEBOUNCE", 0.01)
    monkeypatch.setattr("wellspring.app.find_system_file_completions", find_system)
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)):
        app._project_root = lambda: tmp_path
        app._file_index_root = tmp_path
        editor = app.query_one("#prompt-editor")
        for query in ("bug", "bug1"):
            editor.load_text(f"@{query}")
            editor.cursor_location = (0, len(query) + 1)
            app._update_file_completions()
        await asyncio.sleep(0.05)

        assert calls == ["bug1"]


@pytest.mark.asyncio
async def test_at_completion_attaches_project_directory(tmp_path: Path) -> None:
    source = tmp_path / "reference-notes"
    source.mkdir()
    (source / "context.md").write_text("context", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.load_text("Review @reference")
        editor.cursor_location = (0, len(editor.text))
        app._update_file_completions()

        assert app.query_one("#prompt-completions").display
        assert app._handle_completion_key("tab")
        await pilot.pause()

        assert editor.text == "Review @reference-notes/ "
        assert app.draft.attachments[0].source == source.resolve()
        assert app.draft.attachments[0].kind == "directory"
        app._show_attachment_preview(app.draft.attachments[0])
        assert app.query_one("#preview-message").render().plain == (
            "Directory preview unavailable"
        )


def test_settings_omit_textual_layout_commands_and_offer_signature_themes() -> None:
    app = WellspringApp()

    command_titles = {
        command.title for command in app.get_system_commands(app.get_default_screen())
    }

    assert command_titles.isdisjoint({"Screenshot", "Keys", "Maximize", "Minimize"})
    assert {"Open config", "Refresh", "Theme", "Quit", "Customize folders"} <= command_titles
    assert "Keymap" not in command_titles
    assert set(app.available_themes) == set(app.SIGNATURE_THEMES)
    assert app.theme == "obsidian-ink"


@pytest.mark.asyncio
async def test_theme_picker_opens_on_current_theme(tmp_path: Path) -> None:
    app = WellspringApp(config_store=ConfigStore(tmp_path / "config.json"))
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test() as pilot:
        app.theme = "sumi-jade"
        await pilot.press("f2", "down", "enter")
        assert isinstance(app.screen, SettingsMenu)
        assert app.screen.dialog_title == "Theme"
        assert app.screen.commands[0].title == "Sumi Jade"
        app.screen.query_one(Input).value = "Parchment"
        await pilot.press("enter")
        assert isinstance(app.screen, SettingsMenu)
        assert app.screen.dialog_title == "Settings"
        assert app.theme == "parchment"
        await pilot.press("escape")
        assert app.screen is app.default_screen


@pytest.mark.asyncio
async def test_selected_theme_is_saved_and_restored(tmp_path: Path) -> None:
    config_store = ConfigStore(tmp_path / "config.json")
    app = WellspringApp(config_store=config_store)
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test() as pilot:
        app.theme = "velvet-plum"
        await pilot.pause()

    assert config_store.reload().ui.theme == "velvet-plum"
    restored = WellspringApp(config_store=config_store)
    assert restored.theme == "velvet-plum"


@pytest.mark.asyncio
async def test_prompt_soft_wraps_without_horizontal_scrolling(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="word " * 100)
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(80, 30)):
        editor = app.query_one("#prompt-editor")

        assert editor.soft_wrap
        assert editor.styles.overflow_x == "hidden"
        assert editor.max_scroll_x == 0


@pytest.mark.asyncio
async def test_prompt_wraps_mixed_cjk_text_without_a_phantom_newline(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(80, 30)):
        editor = app.query_one("#prompt-editor")
        width = editor.wrap_width
        prefix = "a " * ((width - 8) // 2)
        text = prefix + "english这是一段测试中文"
        editor.load_text(text)
        sections = editor.wrapped_document.get_sections(0)

        assert "".join(sections) == text
        assert "\n" not in editor.text
        assert len(sections) == 2
        assert cell_len(sections[0]) >= width - 2

        editor.cursor_location = (0, len(text))
        editor.insert("继续")
        assert "".join(editor.wrapped_document.get_sections(0)) == text + "继续"


@pytest.mark.asyncio
async def test_settings_controls_and_dismissal(tmp_path: Path) -> None:
    app = WellspringApp()
    app.store = DraftStore(tmp_path / "draft.json")
    opened: list[bool] = []
    reloaded: list[bool] = []
    refreshed: list[bool] = []
    app._open_config = lambda: opened.append(True)  # type: ignore[method-assign]
    app._reload_config = lambda: reloaded.append(True)  # type: ignore[method-assign]

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        settings = app.query_one("#settings-menu")
        editor_pane = app.query_one("#editor-pane")
        editor = app.query_one("#prompt-editor")

        assert not app.query("#top-bar, #api-settings, #save, #masthead, Header")
        assert "ctrl+s" not in app.active_bindings
        assert editor_pane.region.y == 0
        assert settings.label.plain == "Settings"
        assert app.query_one("#deliver").region.right == editor_pane.region.right
        assert settings.region.y == app.query_one("#select-all").region.y
        assert not app.query("#clear, #add-attachment, #status, Footer")
        assert not app.query_one("#copy").display

        await pilot.click("#settings-menu")
        await pilot.pause()
        assert isinstance(app.screen, SettingsMenu)
        await pilot.press("escape")
        assert app.screen is app.default_screen
        assert app.focused is editor

        for shortcut in ("f2", "ctrl+p"):
            await pilot.press(shortcut)
            assert isinstance(app.screen, SettingsMenu)
            await pilot.click("#settings-close")
            assert app.screen is app.default_screen
            assert app.focused is editor

        app.action_refresh_workspace = lambda: refreshed.append(True)  # type: ignore[method-assign]
        commands = {command.title: command for command in app.get_system_commands(app.screen)}
        commands["Open config"].callback()
        commands["Refresh"].callback()
        assert opened == [True]
        assert reloaded == [True]
        assert refreshed == [True]


def assert_centered_dialog(app: WellspringApp) -> None:
    region = app.screen.query_one(".settings-dialog").region
    assert 0 < region.x and region.right < app.size.width
    assert 0 < region.y and region.bottom < app.size.height
    assert abs(region.x * 2 + region.width - app.size.width) <= 1
    assert abs(region.y * 2 + region.height - app.size.height) <= 1


@pytest.mark.asyncio
async def test_settings_and_keymap_resize_and_scroll_without_reflowing_editor(tmp_path: Path) -> None:
    app = WellspringApp()
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(180, 50)) as pilot:
        await pilot.pause()
        editor_pane = app.query_one("#editor-pane")
        original_region = editor_pane.region
        await pilot.press("f2")
        assert_centered_dialog(app)
        assert editor_pane.region == original_region
        wide_dialog = app.screen.query_one(".settings-dialog").region
        assert 80 <= wide_dialog.width <= 96 and wide_dialog.height > 22
        choices = app.screen.query_one(OptionList)
        assert choices.virtual_size.height == 3 * choices.option_count - 1
        assert choices.max_scroll_y == 0
        await pilot.resize_terminal(100, 50)
        await pilot.pause()
        assert app.default_screen.has_class("stacked")
        assert app.screen.has_class("settings-compact")
        assert app.screen.query_one(".settings-dialog").region.width < wide_dialog.width
        await pilot.resize_terminal(52, 18)
        await pilot.pause()
        assert_centered_dialog(app)
        choices = app.screen.query_one(OptionList)
        assert choices.max_scroll_y > 0
        await pilot.press("pagedown")
        assert choices.scroll_y > 0
        await pilot.press("escape")
        assert app.default_screen.has_class("stacked")
        assert app.query_one("#deliver").region.right == editor_pane.region.right
        assert app.query_one("#folder-row").region.bottom <= editor_pane.region.bottom
        await pilot.click("#help")
        await pilot.pause()
        assert isinstance(app.screen, KeymapScreen)
        assert_centered_dialog(app)
        assert not app.default_screen.query("HelpPanel, KeyPanel")
        keymap = app.screen.query_one("#keymap-scroll", VerticalScroll)
        table = app.screen.query_one("#keymap-table", Static).content
        assert any("Copy selection" in cell.plain for cell in table.columns[1].cells)
        assert any(cell.plain == "Select all" for cell in table.columns[1].cells)
        assert app.focused is keymap
        assert keymap.max_scroll_y > 0
        await pilot.press("pagedown")
        assert keymap.scroll_y > 0
        await pilot.resize_terminal(180, 50)
        await pilot.pause()
        assert_centered_dialog(app)
        assert not app.screen.has_class("settings-compact")
        assert app.screen.query_one(".settings-dialog").region.width == wide_dialog.width
        await pilot.click("#settings-close")
        assert app.screen is app.default_screen
        await pilot.press("f1", "escape")
        assert app.screen is app.default_screen
        assert editor_pane.region == original_region
        assert app.focused is app.query_one("#prompt-editor")


@pytest.mark.asyncio
async def test_refresh_command_rebuilds_file_index(tmp_path: Path) -> None:
    app = WellspringApp(config_store=ConfigStore(tmp_path / "config.json"))
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)):
        app._project_root = lambda: tmp_path
        app._file_index_root = tmp_path
        app._file_search_index = None
        added = tmp_path / "added-after-launch.md"
        added.touch()

        app._reload_config_command()
        editor = app.query_one("#prompt-editor")
        editor.load_text("@added-after")
        editor.cursor_location = (0, len(editor.text))
        app._update_file_completions()

        options = app.query_one("#prompt-completions")
        assert options.display
        assert options.options[0].prompt == "added-after-launch.md"


@pytest.mark.asyncio
async def test_all_surfaces_and_buttons_stay_consistent_across_themes(tmp_path: Path) -> None:
    app = WellspringApp(config_store=ConfigStore(tmp_path / "config.json"))
    app.draft = Draft(text="Plain text")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        editor = app.query_one("#prompt-editor")
        deliver = app.query_one("#deliver")
        select_all = app.query_one("#select-all")
        for theme_name in app.SIGNATURE_THEMES:
            app.theme = theme_name
            await pilot.pause()
            palette = get_palette(theme_name)

            if theme_name == "obsidian-ink":
                assert app.native_ansi_color
                assert app.screen.styles.background.hex == "ansi_default"
                for widget in (
                    editor,
                    app.query_one("#attachments"),
                    app.query_one("#text-preview"),
                    app.query_one("#preview-message"),
                ):
                    assert widget.styles.background.hex == "ansi_default"
            else:
                assert app.screen.styles.background.hex == palette.canvas.upper()
                assert editor.styles.background.hex == palette.surface.upper()
            assert editor.styles.color.hex == palette.ink.upper()
            assert deliver.styles.background.hex == palette.primary.upper()
            assert deliver.styles.color.hex == palette.primary_fg.upper()
            assert select_all.styles.background == deliver.styles.background
            assert select_all.styles.color == deliver.styles.color
            for selector in (
                "#prompts",
                "#quick-rewrite-btn",
                "#browse-files",
                "#reset-folder",
                "#insert-attachment",
                "#replace-attachment",
                "#remove-attachment",
            ):
                button = app.query_one(selector)
                assert button.styles.background.is_transparent
                assert button.styles.color == app.query_one("#help").styles.color
            assert editor.theme == f"ws-{theme_name}"


@pytest.mark.asyncio
async def test_workspace_labels_and_hints_follow_the_layout() -> None:
    app = WellspringApp()
    async with app.run_test(size=(195, 54)) as pilot:
        folder = app.query_one("#folder-name")
        path = app.query_one("#folder-path")
        reset = app.query_one("#reset-folder")
        assert folder.render().plain == "FILES"
        assert path.region.y > folder.region.bottom
        assert path.region.y == app.query_one("#browse-files").region.y == reset.region.y
        assert reset.region.width > 3
        assert not app.query_one("#attachments").show_header

        progress = app.query_one("#progress")
        keys = app.query_one("#session-keys")
        assert progress.display and "@ files" in progress.render().plain
        assert progress.region.y == app.query_one("#prompt-header").region.y
        assert "@ files" not in keys.render().plain and "\n" not in keys.render().plain
        assert keys.region.y == app.query_one("#session-mode").region.y
        assert "F5 Copy" in keys.render().plain
        app._set_status("Rewriting…")
        assert progress.display and progress.render().plain == "Rewriting…"
        app._set_status("")
        await pilot.resize_terminal(100, 54)
        await pilot.pause()
        assert not app.query_one("#session-banner").display
        assert progress.display and "@ files" in progress.render().plain
        refresh = app.query_one("#refresh-workspace")
        assert "Reset" in refresh.label.plain
        assert refresh.region.right == reset.region.right
        assert app.query_one("#preview-header").region.y > app.query_one("#attachment-actions").region.bottom
        assert app.query_one("#select-all").region.x == app.query_one("#prompt-editor").region.x


@pytest.mark.asyncio
async def test_layout_uses_aspect_ratio_and_splitter_is_draggable(tmp_path: Path) -> None:
    app = WellspringApp()
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(140, 44)) as pilot:
        await pilot.pause()
        assert not app.screen.has_class("stacked")
        assert not app.query("#height-handle")
        original_width = app._horizontal_split
        original_editor_cells = app.query_one("#editor-pane").size.width
        original_tabs_width = app.query_one("#draft-tabs").size.width
        original_attachments_height = app.query_one("#attachments").size.height

        await pilot.mouse_down("#tabs-handle")
        await pilot.hover("#prompt-region", offset=(32, 8))
        await pilot.mouse_up("#tabs-handle")
        await pilot.pause()
        assert app.query_one("#draft-tabs").size.width > original_tabs_width
        assert app.query_one("#select-all").region.x == app.query_one("#tabs-handle").region.right
        assert app.query_one("#quick-rewrite-btn").region.right <= app.query_one("#help").region.x

        await pilot.mouse_down("#tabs-handle")
        await pilot.hover("#prompt-region", offset=(42, 8))
        await pilot.mouse_up("#tabs-handle")
        await pilot.pause()
        assert app.query_one("#utility-actions").region.y > app.query_one("#select-all").region.y
        assert app.query_one("#actions").max_scroll_x == 0

        await pilot.mouse_down("#attachments-handle")
        await pilot.hover("#side-pane", offset=(10, 16))
        await pilot.mouse_up("#attachments-handle")
        await pilot.pause()
        assert app.query_one("#attachments").size.height > original_attachments_height

        await pilot.mouse_down("#width-handle")
        await pilot.hover("#workspace", offset=(70, 10))
        await pilot.mouse_up("#width-handle")
        await pilot.pause()
        assert app._horizontal_split < original_width
        assert app.query_one("#editor-pane").size.width < original_editor_cells

    compact_app = WellspringApp()
    compact_app.draft = Draft(text="")
    compact_app.store = DraftStore(tmp_path / "compact-draft.json")
    async with compact_app.run_test(size=(95, 40)) as pilot:
        await pilot.pause()
        workspace = compact_app.query_one("#workspace")
        side_pane = compact_app.query_one("#side-pane")
        refresh = compact_app.query_one("#refresh-workspace")

        assert not compact_app.screen.has_class("stacked")
        assert workspace.max_scroll_x == 0
        assert side_pane.region.right <= workspace.content_region.right
        assert refresh.region.right <= workspace.content_region.right

    tall_app = WellspringApp()
    tall_app.draft = Draft(text="")
    tall_app.store = DraftStore(tmp_path / "tall-draft.json")
    async with tall_app.run_test(size=(100, 70)):
        assert tall_app.screen.has_class("stacked")


@pytest.mark.asyncio
async def test_same_file_can_be_referenced_multiple_times_replaced_and_removed(
    tmp_path: Path,
) -> None:
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"
    first.write_text("first", encoding="utf-8")
    second.write_text("second", encoding="utf-8")
    app = WellspringApp()
    app.draft = Draft(text="Check ")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.cursor_location = (0, len(editor.text))
        app._add_attachment(first)
        editor.insert("and compare ")
        app._add_attachment(first)
        await pilot.pause()

        assert len(app.draft.attachments) == 1
        assert editor.text.count("@first.py") == 2
        assert app._attachment_counts[app.draft.attachments[0].id] == 2

        # Insert a third reference via the Insert button.
        app.selected_attachment_id = app.draft.attachments[0].id
        await pilot.click("#insert-attachment")
        await pilot.pause()
        assert editor.text.count("@first.py") == 3

        # Replace all occurrences atomically with second.py.
        app._replace_attachment(app.draft.attachments[0].id, second)
        await pilot.pause()
        assert "@first.py" not in editor.text
        assert editor.text.count("@second.py") == 3
        assert len(app.draft.attachments) == 1

        # Remove all occurrences in one click.
        app.selected_attachment_id = app.draft.attachments[0].id
        await pilot.click("#remove-attachment")
        await pilot.pause()
        assert "@second.py" not in editor.text
        assert "  " not in editor.text
        assert app.draft.attachments == []


@pytest.mark.asyncio
async def test_copy_button_copies_formatted_prompt_with_resolved_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "notes with spaces.md"
    source.write_text("notes", encoding="utf-8")
    copied: list[str] = []
    monkeypatch.setattr(
        "wellspring.app.copy_to_system_clipboard",
        lambda text: (copied.append(text), True)[1],
    )
    app = WellspringApp()
    app.draft = Draft(text="Line 1\n\nLine 2 ")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.cursor_location = (2, len("Line 2 "))
        app._add_attachment(source)
        await pilot.press("f5")
        assert copied.pop() == 'Line 1\n\nLine 2 @"notes with spaces.md"'
        await pilot.click("#select-all")
        await pilot.click("#copy")
        await pilot.pause()

        assert copied == ['Line 1\n\nLine 2 @"notes with spaces.md"']


@pytest.mark.asyncio
async def test_edit_mode_writes_formatted_file_and_preserves_draft_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if key.startswith("ANTIGRAVITY_"):
            monkeypatch.delenv(key, raising=False)
    edit_file = tmp_path / "prompt.txt"
    edit_file.write_text("Initial buffer ", encoding="utf-8")
    attached = tmp_path / "spec.md"
    attached.write_text("spec", encoding="utf-8")
    draft_store = DraftStore(tmp_path / "draft.json")
    draft_store.save(Draft(text="Persistent draft"))

    app = WellspringApp(edit_path=edit_file)
    app.store = draft_store

    async with app.run_test(size=(120, 40)) as pilot:
        editor = app.query_one("#prompt-editor")
        assert app.editor_session is not None
        assert app.editor_session.cwd == tmp_path.resolve()
        assert app.editor_session.caller == "External Editor"
        assert editor.text == "Initial buffer "
        assert app.query_one("#deliver").label.plain == "Return ↵"
        editor.cursor_location = (0, len(editor.text))
        app._add_attachment(attached)
        await pilot.click("#deliver")
        await app.workers.wait_for_complete()
        await pilot.pause()

    assert edit_file.read_text(encoding="utf-8") == "Initial buffer @spec.md"
    assert draft_store.load().text == "Persistent draft"


@pytest.mark.asyncio
async def test_quit_in_edit_mode_leaves_original_file_unchanged(tmp_path: Path) -> None:
    edit_file = tmp_path / "prompt.txt"
    edit_file.write_text("Original", encoding="utf-8")
    app = WellspringApp(edit_path=edit_file)
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        app.query_one("#prompt-editor").load_text("Unsaved edit")
        await pilot.press("ctrl+q")

    assert edit_file.read_text(encoding="utf-8") == "Original"


@pytest.mark.asyncio
async def test_pi_edit_mode_preserves_skill_syntax_and_writes_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    skill_file = tmp_path / ".pi" / "skills" / "blueprint" / "SKILL.md"
    skill_file.parent.mkdir(parents=True)
    skill_file.write_text(
        "---\nname: blueprint\ndescription: Analyze architecture\n---\nBody",
        encoding="utf-8",
    )
    edit_file = tmp_path / "pi-prompt.txt"
    edit_file.write_text("", encoding="utf-8")
    attached = tmp_path / "main.py"
    attached.write_text("pass", encoding="utf-8")

    app = WellspringApp(edit_path=edit_file, edit_caller="pi")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        assert app.editor_session is not None
        assert app.editor_session.caller == "Pi"

        editor = app.query_one("#prompt-editor")
        editor.load_text("Run /skill:blueprint on ")
        editor.cursor_location = (0, len(editor.text))
        app._add_attachment(attached)
        await pilot.click("#deliver")
        await pilot.pause()

    assert edit_file.read_text(encoding="utf-8") == "Run /skill:blueprint on @main.py"


@pytest.mark.asyncio
async def test_antigravity_edit_mode_discovers_local_skills_and_formats_slash_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    visible_skill = tmp_path / ".agents" / "skills" / "blueprint" / "SKILL.md"
    hidden_skill = tmp_path / ".agents" / "skills" / "internal" / "SKILL.md"
    visible_skill.parent.mkdir(parents=True)
    hidden_skill.parent.mkdir(parents=True)
    visible_skill.write_text(
        "---\nname: blueprint\ndescription: Analyze architecture\n---\nBody",
        encoding="utf-8",
    )
    hidden_skill.write_text(
        "---\nname: internal\ndescription: Hidden\ndisable-slash-command: true\n---\nBody",
        encoding="utf-8",
    )
    edit_file = tmp_path / "agy-prompt.txt"
    edit_file.write_text("", encoding="utf-8")
    attached = tmp_path / "main.py"
    attached.write_text("pass", encoding="utf-8")

    app = WellspringApp(edit_path=edit_file, edit_caller="antigravity")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)) as pilot:
        assert app.editor_session is not None
        assert app.editor_session.caller == "Antigravity"
        skill_names = [skill.name for skill in app._available_skills()]
        assert "blueprint" in skill_names
        assert "internal" not in skill_names

        editor = app.query_one("#prompt-editor")
        editor.load_text("Run /skill:blueprint on ")
        editor.cursor_location = (0, len(editor.text))
        app._add_attachment(attached)
        await pilot.click("#deliver")
        await pilot.pause()

    assert edit_file.read_text(encoding="utf-8") == "Run /blueprint on @main.py"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filename", "caller", "expected"),
    [
        ("claude-prompt-1234.md", "Claude Code", "Run /blueprint on @main.py"),
        # Any other file must stay literal.
        ("notes.md", "External Editor", "Run /skill:blueprint on @main.py"),
    ],
)
async def test_claude_code_edit_mode_formats_only_prompt_buffers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    caller: str,
    expected: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    skill = tmp_path / ".claude" / "skills" / "blueprint" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: blueprint\n---\nBody", encoding="utf-8")
    edit_file = tmp_path / filename
    edit_file.write_text("Run /skill:blueprint on @main.py", encoding="utf-8")

    app = WellspringApp(edit_path=edit_file)
    async with app.run_test(size=(120, 40)) as pilot:
        assert app.editor_session is not None
        assert app.editor_session.caller == caller
        assert "blueprint" in [item.name for item in app._available_skills()]
        await pilot.click("#deliver")
        await pilot.pause()

    assert edit_file.read_text(encoding="utf-8") == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filename", "caller", "expected"),
    [
        ("antigravity-prompt-1234.txt", "Antigravity", "Run /blueprint on @main.py"),
        ("jetski-prompt-1234.txt", "Antigravity", "Run /blueprint on @main.py"),
        # Any other file must stay literal even when ANTIGRAVITY_* env vars are present.
        ("notes.md", "External Editor", "Run /skill:blueprint on @main.py"),
        ("implementation_plan.md", "External Editor", "Run /skill:blueprint on @main.py"),
    ],
)
async def test_antigravity_edit_mode_formats_only_prompt_buffers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    caller: str,
    expected: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTIGRAVITY_TEST_SESSION", "1")
    (tmp_path / ".git").mkdir()
    edit_file = tmp_path / "antigravity" / filename
    edit_file.parent.mkdir()
    edit_file.write_text("Run /skill:blueprint on @main.py", encoding="utf-8")

    app = WellspringApp(edit_path=edit_file)
    async with app.run_test(size=(120, 40)) as pilot:
        assert app.editor_session is not None
        assert app.editor_session.caller == caller
        await pilot.click("#deliver")
        await pilot.pause()

    assert edit_file.read_text(encoding="utf-8") == expected


@pytest.mark.parametrize(
    ("file", "editor", "available", "expected"),
    [
        ("/tmp/antigravity-prompt-1234.txt", "nvim", {"nvim", "vim", "vi"}, None),
        ("/tmp/jetski-prompt-5678.txt", "nvim", {"nvim", "vim", "vi"}, None),
        (
            "/home/u/.gemini/antigravity-cli/keybindings.json",
            "nvim",
            {"nvim", "vim", "vi"},
            ["/bin/nvim", "/home/u/.gemini/antigravity-cli/keybindings.json"],
        ),
        (
            "/home/u/.gemini/antigravity-cli/brain/1/implementation_plan.md",
            "code --wait",
            {"code", "vim", "vi"},
            ["/bin/code", "--wait", "/home/u/.gemini/antigravity-cli/brain/1/implementation_plan.md"],
        ),
        (
            "/tmp/project-setup-1/setup.sh",
            "",
            {"vim", "vi"},
            ["/bin/vim", "/tmp/project-setup-1/setup.sh"],
        ),
        (
            "/repo/README.md",
            "wellspring-agy",
            {"vim", "vi"},
            ["/bin/vim", "/repo/README.md"],
        ),
        (
            "/repo/README.md",
            "",
            {"vi"},
            ["/bin/vi", "/repo/README.md"],
        ),
    ],
)
def test_antigravity_entry_point_sends_only_prompts_to_wellspring(
    monkeypatch: pytest.MonkeyPatch,
    file: str,
    editor: str,
    available: set[str],
    expected: list[str] | None,
) -> None:
    import wellspring

    composed: list[str] = []
    launched: list[list[str]] = []

    def fake_run(command: list[str], *, check: bool) -> SimpleNamespace:
        launched.append(command)
        return SimpleNamespace(returncode=5)

    monkeypatch.setenv("EDITOR", editor)
    monkeypatch.setattr("wellspring.os.name", "posix")
    monkeypatch.setattr("sys.argv", ["wellspring-agy", file])
    monkeypatch.setattr(
        "wellspring.shutil.which",
        lambda name: f"/bin/{name}" if name in available else None,
    )
    monkeypatch.setattr("wellspring.subprocess.run", fake_run)
    monkeypatch.setattr(
        "wellspring._run_editor_wrapper", lambda prog, caller: composed.append(prog)
    )

    if expected is None:
        wellspring.main_antigravity_edit()
        assert composed == ["wellspring-agy"] and launched == []
    else:
        with pytest.raises(SystemExit) as exit_info:
            wellspring.main_antigravity_edit()
        assert exit_info.value.code == 5
        assert composed == [] and launched == [expected]


@pytest.mark.parametrize(
    ("file", "editor", "expected"),
    [
        ("/tmp/claude-prompt-1.md", "nvim", None),
        ("/cfg/plans/plan.md", "nvim", ["/bin/nvim", "/cfg/plans/plan.md"]),
        ("/cfg/plans/plan.md", "", ["/bin/code", "-w", "/cfg/plans/plan.md"]),
        ("/repo/CLAUDE.md", "nvim -p", ["/bin/nvim", "-p", "/repo/CLAUDE.md"]),
        ("/repo/CLAUDE.md", "", ["/bin/code", "/repo/CLAUDE.md"]),
        ("/repo/CLAUDE.md", "wellspring-claude", ["/bin/code", "/repo/CLAUDE.md"]),
    ],
)
def test_claude_entry_point_sends_only_prompts_to_wellspring(
    monkeypatch: pytest.MonkeyPatch, file: str, editor: str, expected: list[str] | None
) -> None:
    import wellspring

    composed: list[str] = []
    launched: list[list[str]] = []

    def fake_run(command: list[str], *, check: bool) -> SimpleNamespace:
        launched.append(command)
        return SimpleNamespace(returncode=3)

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/cfg")
    monkeypatch.setenv("EDITOR", editor)
    monkeypatch.setattr("sys.argv", ["wellspring-claude", file])
    monkeypatch.setattr("wellspring.shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr("wellspring.subprocess.run", fake_run)
    monkeypatch.setattr(
        "wellspring._run_editor_wrapper", lambda prog, caller: composed.append(prog)
    )

    if expected is None:
        wellspring.main_claude_edit()
        assert composed == ["wellspring-claude"] and launched == []
    else:
        with pytest.raises(SystemExit) as exit_info:
            wellspring.main_claude_edit()
        assert exit_info.value.code == 3
        assert composed == [] and launched == [expected]


@pytest.mark.parametrize(
    ("file", "editor", "expected"),
    [
        ("/tmp/pi-editor-abc123/prompt.md", "nvim", None),
        ("/repo/prompt.md", "code --wait", ["/bin/code", "--wait"]),
        ("/tmp/pi-editor-abc123/other.md", "nvim", ["/bin/nvim"]),
        ("/repo/.git/COMMIT_EDITMSG", "wellspring-pi", ["/bin/nano"]),
    ],
)
def test_pi_entry_point_protects_non_prompt_files_in_legacy_shells(
    monkeypatch: pytest.MonkeyPatch, file: str, editor: str, expected: list[str] | None
) -> None:
    import wellspring

    monkeypatch.setenv("EDITOR", editor)
    monkeypatch.setattr("sys.argv", ["wellspring-pi", file])
    monkeypatch.setattr("wellspring.shutil.which", lambda name: f"/bin/{name}")
    composed = []
    monkeypatch.setattr(
        wellspring, "_run_editor_wrapper", lambda prog, caller: composed.append((prog, caller))
    )

    def fake_run(command: list[str], *, check: bool) -> SimpleNamespace:
        assert expected is not None and command == [*expected, file]
        return SimpleNamespace(returncode=4)

    monkeypatch.setattr("wellspring.subprocess.run", fake_run)
    if expected is None:
        wellspring.main_pi_edit()
        assert composed == [("wellspring-pi", "pi")]
    else:
        with pytest.raises(SystemExit) as exit_info:
            wellspring.main_pi_edit()
        assert exit_info.value.code == 4 and not composed


def test_ensure_tty_stdio_rebinds_piped_stderr_to_stdout_tty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from wellspring import _ensure_tty_stdio

    duped: list[tuple[int, int]] = []
    monkeypatch.setattr("wellspring.os.name", "posix")
    monkeypatch.setattr("wellspring.os.isatty", lambda fd: fd in {0, 1})
    monkeypatch.setattr("wellspring.os.dup2", lambda src, dst: duped.append((src, dst)))

    class FakeStream:
        def __init__(self, fd: int) -> None:
            self._fd = fd

        def fileno(self) -> int:
            return self._fd

    monkeypatch.setattr("wellspring.sys.__stdin__", FakeStream(0))
    monkeypatch.setattr("wellspring.sys.__stdout__", FakeStream(1))
    monkeypatch.setattr("wellspring.sys.__stderr__", FakeStream(2))

    _ensure_tty_stdio()

    assert duped == [(1, 2)]


@pytest.mark.asyncio
async def test_system_search_can_be_disabled_in_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr("wellspring.app.SYSTEM_COMPLETION_DEBOUNCE", 0.01)
    monkeypatch.setattr(
        "wellspring.app.find_system_file_completions",
        lambda _root, query, **_kwargs: calls.append(query) or [],
    )
    config_store = ConfigStore(tmp_path / "config.json")
    config = WellspringConfig.from_dict({"version": 1, "fileSearch": {"systemSearch": False}})
    config_store.save(config)
    app = WellspringApp(config_store=config_store)
    app.draft = Draft(text="")
    app.store = DraftStore(tmp_path / "draft.json")

    async with app.run_test(size=(120, 40)):
        app._project_root = lambda: tmp_path
        editor = app.query_one("#prompt-editor")
        editor.load_text("@longquery")
        editor.cursor_location = (0, len(editor.text))
        app._update_file_completions()
        await asyncio.sleep(0.05)

        assert calls == []


def test_app_import_defers_httpx_and_package_exports_app_lazily() -> None:
    import subprocess
    import sys

    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, wellspring.config; "
                "assert 'textual' not in sys.modules; "
                "import wellspring.app; "
                "assert 'httpx' not in sys.modules; "
                "assert 'PIL' not in sys.modules; "
                "from wellspring import WellspringApp; "
                "assert WellspringApp is wellspring.app.WellspringApp"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr
