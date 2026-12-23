from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from PIL import Image
from textual.widgets import TextArea
from textual.widgets.text_area import Selection

from ghostwriter.app import GhostwriterApp
from ghostwriter.config import ConfigStore
from ghostwriter.file_screens import FileTreeScreen, FolderInput
from ghostwriter.model import Draft
from ghostwriter.pi import PiTarget
from ghostwriter.prompt_screens import FolderSettingsScreen, PromptTemplateScreen
from ghostwriter.rewrite import ChatSession
from ghostwriter.rewrite.screens import ReviewDecision, RewriteReviewScreen
from ghostwriter.targets import Skill


def test_settings_migrate_and_preserve_other_keys(tmp_path: Path) -> None:
    legacy = tmp_path / "config.json"
    original = json.dumps({"ui": {"theme": "nord", "custom": 42}, "skillDirectories": []})
    legacy.write_text(original)
    store = ConfigStore(tmp_path / "settings.js")
    assert store.load().ui.theme == "nord"
    assert legacy.read_text() == original
    store.update({"ui.theme": "gruvbox"})
    source = store.path.read_text().strip()
    assert source.startswith("export default ") and source.endswith(";")
    assert json.loads(source[15:-1])["ui"] == {"theme": "gruvbox", "custom": 42}
    assert store.reload().skill_directories == ()
    store.path.write_text("export default {ui: process.exit()};")
    with pytest.raises(ValueError):
        store.update({"ui.theme": "nord"})
    assert "process.exit" in store.path.read_text()


@pytest.mark.asyncio
async def test_tree_batch_and_folder_search_are_independent_of_target(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "match.txt").touch()
    folder = tmp_path / "other folder"
    folder.mkdir()
    for name in ("a.png", "b.png"):
        Image.new("RGB", (4, 4)).save(folder / name)
    (folder / "match.txt").touch()
    monkeypatch.chdir(project)
    app = GhostwriterApp(target_providers=[])
    async with app.run_test(size=(120, 40)) as pilot:
        field = app.query_one(FolderInput)
        assert field.value == str(project)
        await pilot.press("ctrl+g")
        assert app.focused is field
        field.value = "../oth"
        await pilot.press("tab")
        assert field.value == "../other folder/"
        await pilot.press("enter")
        assert app._search_root() == folder and app._project_root() == project
        await pilot.click("#browse-files")
        assert isinstance(app.screen, FileTreeScreen)
        tree = app.screen.browser
        assert tree.path == folder
        await pilot.pause()
        await pilot.press("down", "space", "down", "space")
        assert list(tree.marked) == [folder / "a.png", folder / "b.png"]
        await pilot.press("ctrl+enter")
        await pilot.pause()
        assert app.screen is app.default_screen
        assert [a.source.name for a in app.draft.attachments] == ["a.png", "b.png"]
        assert all(a.kind == "image" for a in app.draft.attachments)
        assert app._serialize_current_draft() == f'@"{folder}/a.png" @"{folder}/b.png"'
        editor = app.query_one("#prompt-editor")
        editor.insert("@match")
        await pilot.pause()
        assert app._completion_candidates[0].path == folder / "match.txt"
        await pilot.click("#reset-folder")
        assert app._search_root() == project
        assert app._completion_candidates[0].path == project / "match.txt"


@pytest.mark.asyncio
async def test_tree_navigation_select_folder_and_replace(tmp_path, monkeypatch):
    root = tmp_path / "root"
    folder = root / "sub"
    folder.mkdir(parents=True)
    (root / "old.md").touch()
    (folder / "new.md").touch()
    monkeypatch.chdir(root)
    app = GhostwriterApp(initial_paths=[root / "old.md"])
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("ctrl+o")
        await pilot.pause()
        tree = app.screen.browser
        await pilot.press("down", "right")
        await pilot.pause()
        assert tree.cursor_node.is_expanded
        await pilot.press("right")
        assert tree.cursor_node.data.path == folder / "new.md"
        await pilot.press("left", "left")
        assert not tree.cursor_node.is_expanded
        await pilot.click(tree, offset=(6, 2))
        await pilot.pause()
        assert list(tree.marked) == [folder]
        assert not tree.cursor_node.is_expanded
        await pilot.press("space", "ctrl+g")
        assert app._search_root() == folder
        assert app.draft.attachments[0].source.name == "old.md"
        await pilot.click("#replace-attachment")
        await pilot.pause()
        assert app.screen.browser.path == folder
        await pilot.press("down", "enter")
        await pilot.pause()
        assert app.draft.attachments[0].source == folder / "new.md"
        await pilot.press("ctrl+o", "backspace")
        await pilot.pause()
        assert app.screen.browser.path == root
        await pilot.press("escape")
        assert app._search_root() == folder


@pytest.mark.asyncio
async def test_library_settings_project_global_session_and_hover(tmp_path):
    project = tmp_path / "project"
    global_dir = tmp_path / "shared"
    linked = tmp_path / "links"
    linked.mkdir()
    for parent, name, flags in (
        (project / ".pi/skills", "local", "disable-model-invocation: true"),
        (global_dir, "auto", "user-invocable: false"),
        (global_dir, "shared", "license: MIT"),
    ):
        path = parent / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(f"---\nname: {name}\ndescription: Test\n{flags}\n---\nBody")
    (linked / "shared").symlink_to(global_dir / "shared")
    prompts = tmp_path / "new-prompts"
    prompts.mkdir()
    (prompts / "one.md").write_text("---\nname: one\n---\nBody")
    app = GhostwriterApp()
    target = PiTarget(42, "abc", project, tmp_path / "pi.sock", skills=(Skill("live"),))
    app.target_providers[0].discover_targets = lambda: [target]
    async with app.run_test(size=(130, 46)) as pilot:
        await pilot.press("f2", "c", "u", "s", "enter")
        assert isinstance(app.screen, FolderSettingsScreen)
        app.screen.query_one("#prompts-path").value = str(prompts)
        app.screen.query_one("#skill-paths").load_text(f"{linked}\n{global_dir}")
        await pilot.press("ctrl+enter", "escape")
        await pilot.pause()
        assert app.config_store.reload().skill_directories == (linked, global_dir)
        app._set_folder(tmp_path)
        assert [x.name for x in app._available_skills()] == ["local", "shared", "live"]
        assert [x.scope for x in app._all_skills()] == ["Project", "Global", "Global", "Session"]
        await pilot.press("ctrl+b")
        await pilot.pause()
        assert isinstance(app.screen, PromptTemplateScreen)
        assert app.screen.templates[0].name == "one"
        skills = app.screen.query_one("#skill-list")
        assert "User only" in skills.options[0].prompt.plain
        await pilot.hover("#skill-list", offset=(3, 2))
        await pilot.pause()
        assert "license: MIT" in str(app.screen.query_one("#library-metadata").content)
        skills.focus()
        skills.highlighted = 2
        await pilot.press("enter")
        assert isinstance(app.screen, PromptTemplateScreen)
        await pilot.press("up", "enter")
        await pilot.pause()
        assert app.query_one("#prompt-editor").text == "/skill:shared "


@pytest.mark.asyncio
async def test_library_crosses_sections_and_click_only_selects(tmp_path):
    app = GhostwriterApp()
    target = PiTarget(
        42, "abc", tmp_path, tmp_path / "pi.sock", skills=(Skill("first"), Skill("last"))
    )
    app.target_providers[0].discover_targets = lambda: [target]
    prompts = app.config.prompt_templates.directory
    (prompts / "one.md").write_text("---\nname: one\n---\nPrompt")
    app.draft = Draft(text="Keep this")
    async with app.run_test(size=(105, 54)) as pilot:
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        skills = screen.query_one("#skill-list")
        templates = screen.query_one("#prompt-template-list")
        details = screen.query_one("#metadata-scroll")
        assert skills.region.y < templates.region.y < details.region.y
        assert app.focused is skills and skills.highlighted == 0
        assert templates.highlighted is None
        assert templates.size.height == 2
        await pilot.press("down", "down")
        assert app.focused is templates and templates.highlighted == 0
        assert skills.highlighted is None
        assert "/prompt:one" in str(details.border_title)
        await pilot.press("up")
        assert app.focused is skills and skills.highlighted == 1
        assert "/skill:last" in str(details.border_title)
        await pilot.press("right", "left")
        assert app.focused is skills and skills.highlighted == 0
        await pilot.press("tab")
        assert app.focused is templates
        await pilot.click(skills, offset=(3, 2))
        await pilot.pause()
        assert app.screen is screen and app.focused is skills
        assert skills.highlighted == 1 and templates.highlighted is None
        assert "/skill:last" in str(details.border_title)
        assert app.default_screen.query_one("#prompt-editor").text == "Keep this"
        await pilot.click(templates, offset=(3, 0))
        await pilot.pause()
        assert app.screen is screen and app.focused is templates
        assert "/prompt:one" in str(details.border_title)
        await pilot.resize_terminal(52, 18)
        await pilot.pause()
        assert skills.size.height >= 2
        insert = screen.query_one("#prompt-template-insert")
        assert insert.region.bottom <= screen.query_one(".settings-dialog").content_region.bottom
        await pilot.click("#prompt-template-insert")
        await pilot.pause()
        assert app.query_one("#prompt-editor").text == "/prompt:one Keep this"


@pytest.mark.asyncio
async def test_selection_copy_rewrite_delete(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GHOSTWRITER_API_KEY", "test")
    copied = []
    monkeypatch.setattr(
        "ghostwriter.app.copy_to_system_clipboard", lambda text: not copied.append(text)
    )
    requests = []

    def reply(request):
        requests.append(json.loads(request.content)["messages"][-1]["content"])
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Rewritten"}, "finish_reason": "stop"}]}
        )

    monkeypatch.setattr(
        "ghostwriter.rewrite.service.ChatSession",
        lambda config, prompt: ChatSession(config, prompt, transport=httpx.MockTransport(reply)),
    )
    app = GhostwriterApp()
    app.draft = Draft(text="private\n\nline one\nline two\n\nprivate end")
    async with app.run_test(size=(120, 40)) as pilot:
        editor = app.query_one("#prompt-editor", TextArea)
        path = tmp_path / "a b.md"
        path.touch()
        app._add_attachment(path)
        editor.move_cursor((2, 3))
        await pilot.press("f6")
        assert editor.selected_text == "line one"
        await pilot.press("f9")
        assert editor.selected_text == "line one\nline two"
        await pilot.click("#copy")
        assert copied == ["line one\nline two"]
        await pilot.press("f8")
        await pilot.pause()
        assert isinstance(app.screen, RewriteReviewScreen)
        assert "private" not in requests[0] and "line two" in requests[0]
        app.screen.dismiss(ReviewDecision("accept", "Rewritten"))
        await pilot.pause()
        assert editor.text == "@a b.md private\n\nRewritten\n\nprivate end"
        editor.selection = Selection((0, 7), (0, 0))
        await pilot.press("ctrl+c", "f5")
        assert copied[1:] == ["@a b.md", '@"a b.md"']
        await pilot.click("#delete")
        assert not app.draft.attachments
        assert editor.text.startswith(" private")
        await pilot.press("ctrl+a")
        assert editor.selected_text == editor.text


@pytest.mark.asyncio
async def test_folder_override_follows_session_change_not_refresh(tmp_path):
    first, second, manual = (tmp_path / name for name in ("first", "second", "manual"))
    for directory in (first, second, manual):
        directory.mkdir()
    one = PiTarget(1, "one", first, tmp_path / "one.sock")
    two = PiTarget(2, "two", second, tmp_path / "two.sock")
    app = GhostwriterApp()
    app.target_providers[0].discover_targets = lambda: [one, two]
    async with app.run_test(size=(120, 40)) as pilot:
        assert app._search_root() == first
        app._set_folder(manual)
        await pilot.press("ctrl+r")
        assert app._search_root() == manual
        app.query_one("#target").value = two.selection_id
        await pilot.pause()
        assert app.query_one(FolderInput).value == str(second)
        assert app._search_root() == second


@pytest.mark.asyncio
async def test_rewrite_rejects_partial_marker_and_stale_result(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "private.md"
    source.touch()
    app = GhostwriterApp(initial_paths=[source])
    app.draft = Draft(text="original")
    requests = []

    async def transform(self, text, **kwargs):
        requests.append(text)
        return "replacement"

    async def choose(screen):
        editor.insert(" changed", (0, len(editor.text)))
        return ReviewDecision("accept", "replacement")

    monkeypatch.setenv("GHOSTWRITER_API_KEY", "test")
    monkeypatch.setattr("ghostwriter.app.RewriteSession.transform", transform)
    monkeypatch.setattr(app, "push_screen_wait", choose)
    async with app.run_test(size=(120, 40)) as pilot:
        editor = app.query_one("#prompt-editor")
        editor.selection = Selection((0, 1), (0, 5))
        await pilot.press("f8")
        await app.workers.wait_for_complete()
        assert not requests
        editor.selection = Selection((0, 12), (0, 20))
        await pilot.press("f8")
        await app.workers.wait_for_complete()
        assert requests == ["original"]
        assert editor.text == "@private.md original changed"


@pytest.mark.asyncio
async def test_mouse_selection_exposes_actions_without_selecting_all(monkeypatch):
    copied = []
    monkeypatch.setattr(
        "ghostwriter.app.copy_to_system_clipboard", lambda text: not copied.append(text)
    )
    app = GhostwriterApp(target_providers=[])
    app.draft = Draft(text="abc def ghi")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.mouse_down("#prompt-editor", offset=(6, 1))
        await pilot.hover("#prompt-editor", offset=(9, 1))
        await pilot.mouse_up("#prompt-editor", offset=(9, 1))
        await pilot.pause()
        assert app.query_one("#prompt-editor").selected_text == "def"
        assert app.query_one("#copy").display
        await pilot.click("#copy")
        assert copied == ["def"]
