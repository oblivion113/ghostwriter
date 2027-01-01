from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.events import Resize
from textual.geometry import Size
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import Button, DataTable, Label, OptionList, Static, TextArea
from textual.widgets.text_area import EditHistory, Selection
from textual.worker import get_current_worker

from .completions import CompletionController
from .config import (
    ConfigStore,
    FileSearchConfig,
    RewriteApiConfig,
    RewriteConfig,
    open_config_file,
    open_desktop_path,
)
from .delivery import EditorSession, copy_to_system_clipboard
from .draft_tabs import (
    MAX_DRAFT_TABS,
    DraftTab,
    DraftTabs,
    TabChoice,
    TabMenuButton,
    TabOptions,
)
from .files import (
    FileCompletion,
    FileSearchIndex,
    looks_like_image,
    read_text_preview,
)
from .image_preview import PreviewPanel
from .integrations import HarnessIntegration, default_integrations, detect_integrations
from .library import (
    PromptTemplate,
    Skill,
    discover_local_skills,
    expand_prompt_references,
    load_prompt_templates,
)
from .model import (
    Attachment,
    Draft,
    DraftStore,
    DraftWorkspace,
    count_attachment_references,
    count_attachment_references_lines,
    format_attachment_editor_path,
    refresh_attachment_editor_paths,
    remove_token_occurrences,
    replace_attachment_token,
    serialize_draft,
)
from .rewrite import (
    PlaceholderIntegrityError,
    RewriteApiError,
    RewriteOptions,
    RewriteSession,
    create_shared_http_client,
)
from .themes import (
    THEME_PALETTES,
    UI_THEMES,
    ThemePalette,
    build_text_area_theme,
    build_textual_theme,
    get_palette,
)
from .widgets import (
    MAX_TABS_WIDTH,
    MIN_TABS_WIDTH,
    MIN_WRITING_WIDTH,
    DragHandle,
    FolderInput,
    PromptPane,
    PromptTextArea,
    SessionBanner,
    WritingArea,
    uses_stacked_layout,
)

if TYPE_CHECKING:
    import httpx

    from .completions import NamedCompletion
    from .screens import FileChoice

FILE_INDEX_WORKER_GROUP = "file-index-build"
MIN_SIDE_PANE_WIDTH = 30
WIDTH_HANDLE_SIZE = 1
MIN_ATTACHMENTS_HEIGHT = 3
MIN_PREVIEW_CHROME = 10
EMPTY_PREVIEW_TEXT = "No attachment selected\nType @ or press Ctrl+O to attach files"
IDLE_PROMPT_HINT = "@ files · / skills & prompts · F4 rewrite"


@dataclass
class DraftView:
    history: EditHistory
    selection: Selection
    attachment_id: str | None


class WellspringApp(App[None]):
    TITLE = ""
    SUB_TITLE = ""
    ENABLE_COMMAND_PALETTE = False
    SUSPENDED_SCREEN_CLASS = "wellspring-suspended"
    CSS_PATH = "wellspring.tcss"
    SIGNATURE_THEMES = frozenset(UI_THEMES)

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "deliver", "Return (Ctrl+G) or copy prompt", priority=True),
        Binding("f1", "help", "Help"),
        Binding("f5", "copy_prompt", "Copy selection or prompt (formatted)"),
        Binding("ctrl+n", "new_draft", "New draft"),
        Binding("ctrl+t", "tab_options", "Rename or delete draft"),
        Binding("ctrl+pageup", "cycle_draft(-1)", "Previous draft", priority=True),
        Binding("ctrl+pagedown", "cycle_draft(1)", "Next draft", priority=True),
        Binding("ctrl+o", "choose_file", "File tree"),
        Binding("ctrl+g", "edit_folder", "Edit Files folder"),
        Binding("ctrl+b", "prompts", "Skills & Prompts"),
        Binding("ctrl+r", "refresh_workspace", "Refresh"),
        Binding("f2", "settings", "Settings"),
        Binding("ctrl+p", "settings", "Settings", show=False),
        Binding("f3", "expand_prompts", "Expand prompts"),
        Binding("f4", "rewrite", "Translate / tidy"),
        Binding("f8", "quick_rewrite", "Quick rewrite"),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(
        self,
        initial_paths: list[Path] | None = None,
        *,
        edit_path: Path | None = None,
        edit_caller: str | None = None,
        config_store: ConfigStore | None = None,
        integrations: Sequence[HarnessIntegration] | None = None,
    ) -> None:
        super().__init__()
        for palette in THEME_PALETTES:
            self.register_theme(build_textual_theme(palette))
        for theme_name in set(self.available_themes) - self.SIGNATURE_THEMES:
            self.unregister_theme(theme_name)

        self.edit_path = edit_path.expanduser() if edit_path is not None else None
        self.edit_caller = edit_caller
        self.editor_session = (
            EditorSession.create(self.edit_path, caller=self.edit_caller)
            if self.edit_path is not None
            else None
        )
        self.store = DraftStore()
        self.config_store = config_store or ConfigStore()
        self.workspace = self._load_workspace()
        self._draft_views: dict[str, DraftView] = {}
        self.config = self.config_store.load()
        self.theme = self.config.ui.theme
        self.integrations = (
            tuple(integrations) if integrations is not None else default_integrations()
        )
        self.selected_attachment_id: str | None = None
        self.initial_paths = initial_paths or []
        self._prompt_editor: PromptTextArea | None = None
        self._preview = PreviewPanel(EMPTY_PREVIEW_TEXT, id="preview-message", markup=False)
        self._shared_http_client: httpx.AsyncClient | None = None
        rewrite_config = self.config.rewrite
        self.rewrite_defaults = RewriteOptions(
            target_language=rewrite_config.default_target_language,
            api=rewrite_config.api,
            system_prompt=rewrite_config.system_prompt,
            instructions=rewrite_config.instructions,
            prompt=rewrite_config.prompt,
        )
        self.prompt_templates: list[PromptTemplate] = []
        self._completions = CompletionController(self)
        self._folder_override: Path | None = None
        self._file_index_root: Path | None = None
        self._file_search_index: FileSearchIndex | None = None
        self._file_index_building_root: Path | None = None
        self._skill_catalog: tuple[Skill, ...] | None = None
        self._attachment_counts: dict[str, int] = {}
        self._status_override: str = ""
        self._last_rendered_status: tuple[bool, str] | None = None
        self._stacked = False
        self._horizontal_split = 0.64
        self._vertical_split = 0.55
        self._attachments_height: int | None = None

    @property
    def draft(self) -> Draft:
        return self.workspace.drafts[self.workspace.active]

    @draft.setter
    def draft(self, draft: Draft) -> None:
        self.workspace.drafts[self.workspace.active] = draft

    @property
    def _completion_candidates(self) -> list[FileCompletion | NamedCompletion]:
        return self._completions.candidates

    def _handle_completion_key(self, key: str) -> bool:
        return self._completions.handle_key(key)

    def _load_workspace(self) -> DraftWorkspace:
        if self.edit_path is None:
            return self.store.load_workspace()
        try:
            content = self.edit_path.read_text(encoding="utf-8")
        except OSError:
            content = ""
        return DraftWorkspace([Draft(text=content)])

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        if action in {
            "deliver",
            "copy_prompt",
            "choose_file",
            "new_draft",
            "cycle_draft",
            "tab_options",
            "refresh_workspace",
            "help",
            "prompts",
            "rewrite",
            "quick_rewrite",
            "expand_prompts",
            "edit_folder",
        }:
            return not isinstance(self.screen, ModalScreen)
        return True

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        """List Wellspring's settings without Textual's widget layout commands."""
        yield SystemCommand(
            "Customize folders",
            "Change the Prompt folder and global Skill folders",
            self.action_configure_folders,
        )
        yield SystemCommand("Theme", "Switch signature color palettes", self.search_themes)
        yield SystemCommand(
            "Configure rewrite API",
            "Set the API key, base URL, and model",
            self.action_configure_api,
        )
        yield SystemCommand(
            "Configure integrations",
            "Set up Ctrl+G external editor integrations",
            self.action_configure_integrations,
        )
        yield SystemCommand(
            "Open config",
            "Open Wellspring's configuration file in the default editor",
            self._open_config_command,
        )
        yield SystemCommand(
            "Refresh",
            "Reload config, Prompts, Skills, and file search",
            self._reload_config_command,
        )
        yield SystemCommand("Quit", "Exit Wellspring", self.action_quit)

    def action_help(self) -> None:
        from .screens import KeymapScreen

        self.screen.set_focus(self._prompt_editor)
        self.push_screen(KeymapScreen(self.screen))

    def action_configure_folders(self) -> None:
        from .screens import FolderSettingsScreen

        try:
            config = self.config_store.reload()
        except (OSError, TypeError, ValueError) as error:
            self.notify(str(error), severity="error")
            return
        self.push_screen(FolderSettingsScreen(config, self._save_folders))

    def _save_folders(self, changes: dict[str, object]) -> None:
        self.config_store.update(changes)
        self._reload_config()
        self.notify("Folders updated")

    def action_settings(self) -> None:
        from .screens import SettingsMenu

        if isinstance(self.screen, ModalScreen):
            return
        self.screen.set_focus(self._prompt_editor)
        self.push_screen(SettingsMenu("Settings", self.get_system_commands(self.screen)))

    def search_themes(self) -> None:
        from .screens import SettingsMenu

        ordered = sorted(
            THEME_PALETTES,
            key=lambda palette: (palette.name != self.theme, palette.name),
        )
        commands = (
            SystemCommand(
                palette.label,
                f"{palette.description} · Current"
                if palette.name == self.theme
                else palette.description,
                partial(setattr, self, "theme", palette.name),
            )
            for palette in ordered
        )
        self.push_screen(SettingsMenu("Theme", commands, back=True))

    def compose(self) -> ComposeResult:
        with Horizontal(id="workspace"):
            with PromptPane():
                with Horizontal(id="prompt-header"):
                    yield Label("DRAFT", classes="section-title")
                    yield Static(IDLE_PROMPT_HINT, id="progress", markup=False)
                with Vertical(id="prompt-region"):
                    yield DraftTabs(self.workspace)
                    yield DragHandle(id="tabs-handle")
                    with WritingArea(id="writing-area"):
                        yield PromptTextArea(
                            self.draft.text,
                            id="prompt-editor",
                            soft_wrap=True,
                            tab_behavior="indent",
                            show_line_numbers=False,
                            placeholder="Write your prompt…",
                        )
                        yield OptionList(id="prompt-completions", markup=False, compact=True)
                        with HorizontalScroll(id="actions", can_focus=False):
                            yield from self._writing_actions()
                with Vertical(id="files-panel"):
                    yield Label("FILES", id="folder-name", classes="section-title", markup=False)
                    with Horizontal(id="folder-row"):
                        yield FolderInput(self._project_root())
                        yield Button(
                            "Tree",
                            id="browse-files",
                            classes="ghost-button",
                            compact=True,
                            flat=True,
                            tooltip="Choose folder or insert files (Ctrl+O)",
                        )
                        yield Button(
                            "↺ Reset",
                            id="reset-folder",
                            classes="ghost-button",
                            compact=True,
                            flat=True,
                            tooltip="Reset to project folder",
                        )
            yield DragHandle(id="width-handle")
            with VerticalScroll(id="side-pane"):
                with Horizontal(id="attachments-header"):
                    yield Label("ATTACHMENTS", id="attachments-title", classes="section-title")
                    yield Button(
                        "↻ Reset",
                        id="refresh-workspace",
                        classes="ghost-button",
                        compact=True,
                        flat=True,
                        tooltip="Refresh Skills, Prompts, and file index (Ctrl+R)",
                    )
                yield DataTable(id="attachments", cursor_type="row", show_header=False)
                yield DragHandle(id="attachments-handle")
                with Horizontal(id="attachment-actions"):
                    yield Button(
                        "Insert",
                        id="insert-attachment",
                        classes="ghost-button",
                        compact=True,
                        flat=True,
                        tooltip="Insert another reference to the selected attachment at cursor",
                    )
                    yield Button(
                        "Replace",
                        id="replace-attachment",
                        classes="ghost-button",
                        compact=True,
                        flat=True,
                        tooltip="Replace every reference to the selected attachment with another file",
                    )
                    yield Button(
                        "Remove",
                        id="remove-attachment",
                        classes="ghost-button danger-action",
                        compact=True,
                        flat=True,
                        tooltip="Remove selected attachment and all of its references",
                    )
                with Horizontal(id="preview-header"):
                    yield Label("PREVIEW", classes="section-title")
                    yield Static("", id="preview-path", markup=False)
                yield self._preview
                yield TextArea(
                    "",
                    id="text-preview",
                    read_only=True,
                    soft_wrap=False,
                    show_line_numbers=False,
                )

        yield SessionBanner(self.editor_session.caller if self.editor_session else None)

    def _writing_actions(self) -> ComposeResult:
        for key, label, classes, hint in (
            ("select-all", "All", "tool-button primary-action", "Select all (Ctrl+A or F7)"),
            ("copy", "Copy", "ghost-button selection-action", "Copy formatted selection (F5)"),
            (
                "rewrite",
                "Rewrite",
                "ghost-button selection-action",
                "Rewrite selection (F4); quick rewrite (F8)",
            ),
            (
                "delete",
                "Delete",
                "ghost-button selection-action danger-action",
                "Delete selection, not source files",
            ),
            ("prompts", "Skills & Prompts", "ghost-button", "Browse Skills & Prompts (Ctrl+B)"),
            (
                "quick-rewrite-btn",
                "Rewrite",
                "ghost-button",
                "Translate or tidy draft (F4); quick rewrite (F8)",
            ),
        ):
            yield Button(label, id=key, classes=classes, compact=True, flat=True, tooltip=hint)
        with Horizontal(id="utility-actions"):
            for key, label, hint in (
                ("help", "Help", "Keyboard shortcuts (F1)"),
                ("settings-menu", "Settings", "Open Settings (F2)"),
            ):
                yield Button(
                    label, id=key, classes="ghost-button", compact=True, flat=True, tooltip=hint
                )
            yield Button(
                "Return ↵" if self.editor_session else "Copy",
                id="deliver",
                classes="tool-button primary-action",
                compact=True,
                flat=True,
                tooltip=(
                    "Write formatted prompt back and exit (Ctrl+Enter)"
                    if self.editor_session
                    else "Copy formatted prompt to clipboard (Ctrl+Enter / F5)"
                ),
            )

    def on_resize(self, event: Resize) -> None:
        self._apply_split(event.size)

    def on_mount(self) -> None:
        self._prompt_editor = self.query_one(PromptTextArea)
        self._apply_theme_palette(get_palette(self.theme))
        self.theme_changed_signal.subscribe(self, self._on_theme_changed, immediate=True)
        table = self.query_one("#attachments", DataTable)
        table.add_column("Attachment")
        table.add_column("×", width=4)
        self.query_one("#prompt-completions", OptionList).display = False
        self.query_one("#text-preview", TextArea).display = False
        self.query_one("#preview-path", Static).display = False
        self._apply_split(self.size)
        if self.config_store.recovered_path is not None:
            self.notify(
                f"Invalid settings preserved at {self.config_store.recovered_path}",
                severity="warning",
            )
        if self._reconcile_attachments(self.draft.text):
            self._persist_draft()
        else:
            self._refresh_attachment_table()
        self.action_refresh_workspace()
        if self.initial_paths:
            self._add_paths(self.initial_paths)
        self._refresh_progress()
        self._prompt_editor.focus()

    def post_display_hook(self) -> None:
        self._preview.sync_image()

    def on_exit_app(self) -> None:
        # Textual stops the terminal driver before on_unmount.
        self._preview.clear_image()

    async def on_unmount(self) -> None:
        self._capture_text()
        self._persist_draft()
        if self._shared_http_client is not None:
            await self._shared_http_client.aclose()
            self._shared_http_client = None

    def _apply_theme_palette(self, palette: ThemePalette) -> None:
        if self._prompt_editor is not None:
            self._prompt_editor.apply_palette(palette)
        preview = self.query_one("#text-preview", TextArea)
        self.query_one(SessionBanner).apply_palette(palette)
        preview_theme = build_text_area_theme(palette, workspace=True)
        preview.register_theme(preview_theme)
        preview.theme = preview_theme.name
        self._display_folder()
        self._update_attachments_title()

    def _on_theme_changed(self, theme: Theme) -> None:
        self._apply_theme_palette(get_palette(theme.name))
        if theme.name == self.config.ui.theme:
            return
        try:
            updated = self.config_store.update({"ui.theme": theme.name})
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not save theme: {error}", severity="warning")
        else:
            self.config = replace(self.config, ui=updated.ui)

    def _refresh_progress(self) -> None:
        state = (bool(self._status_override), self._status_override or IDLE_PROMPT_HINT)
        if state == self._last_rendered_status:
            return
        self._last_rendered_status = state
        progress = self.query_one("#progress", Static)
        progress.set_class(state[0], "active-status")
        progress.update(state[1])

    def _update_attachments_title(self) -> None:
        palette = get_palette(self.theme)
        count = len(self.draft.attachments)
        title = Text("ATTACHMENTS")
        if count:
            title.append("  ")
            title.append(
                f" {count} ",
                style=Style(bold=True, color=palette.secondary, bgcolor=palette.panel),
            )
        self.query_one("#attachments-title", Label).update(title)

    def _persist_draft(self) -> None:
        if self.edit_path is None:
            self.store.save_workspace(self.workspace)

    def action_new_draft(self) -> None:
        if len(self.workspace.drafts) >= MAX_DRAFT_TABS:
            self.notify(f"Maximum of {MAX_DRAFT_TABS} draft tabs reached", severity="warning")
            return
        self.workspace.drafts.append(Draft())
        self._switch_draft(len(self.workspace.drafts) - 1)

    def action_cycle_draft(self, step: int) -> None:
        self._switch_draft((self.workspace.active + step) % len(self.workspace.drafts))

    def action_tab_options(self, index: int | None = None) -> None:
        target = self.workspace.active if index is None else index
        if not (0 <= target < len(self.workspace.drafts)):
            return
        self._capture_text()
        self.screen.set_focus(self._prompt_editor)
        self.push_screen(
            TabOptions(self.workspace.drafts[target], target + 1),
            partial(self._apply_tab_choice, target),
        )

    def _apply_tab_choice(self, index: int, choice: TabChoice | None) -> None:
        if choice is None or not (0 <= index < len(self.workspace.drafts)):
            return
        if choice.action == "close":
            if index == self.workspace.active:
                self._switch_draft(index, close=True)
            else:
                removed = self.workspace.drafts.pop(index)
                self._draft_views.pop(removed.id, None)
                if index < self.workspace.active:
                    self.workspace.active -= 1
                self.query_one(DraftTabs).sync()
                self._persist_draft()
        else:
            self.workspace.drafts[index].title = choice.title
            self.query_one(DraftTabs).sync()
            self._persist_draft()

    def _switch_draft(self, index: int, *, close: bool = False) -> None:
        editor = self.query_one(PromptTextArea)
        editor.focus()
        if not close and index == self.workspace.active:
            return
        drafts = self.workspace.drafts
        if close:
            drafts.pop(index)
            if not drafts:
                drafts.append(Draft())
            index = min(index, len(drafts) - 1)
        else:
            self._capture_text()
            self._draft_views[self.draft.id] = DraftView(
                editor.history, editor.selection, self.selected_attachment_id
            )
        self._completions.hide()
        self._reset_attachment_preview()
        self.workspace.active = index
        view = self._draft_views.pop(self.draft.id, None)
        # load_text clears its history; leave the outgoing tab's undo stack intact.
        editor.history = replace(editor.history)
        editor.load_text(self.draft.text)
        if view:
            editor.history = view.history
            editor.selection = view.selection
        self.selected_attachment_id = view.attachment_id if view else None
        self._refresh_attachment_markers()
        if not self._reconcile_attachments(editor.text):
            self._refresh_attachment_table()
        self.query_one(DraftTabs).sync()
        self._persist_draft()

    def _open_config(self) -> None:
        open_config_file(self.config_store.path)

    @staticmethod
    def _open_prompt_template_directory(directory: Path) -> None:
        directory = directory.expanduser()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        open_desktop_path(directory)

    def _open_config_command(self) -> None:
        try:
            self._open_config()
        except OSError as error:
            self.notify(f"Could not open config: {error}", severity="error")
        else:
            self.notify("Config opened. Save it, then choose Refresh.")

    def action_configure_api(self) -> None:
        from .rewrite.screens import ApiSettingsScreen

        try:
            api = self.config_store.reload().rewrite.api
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not read API settings: {error}", severity="error")
            return
        self.push_screen(ApiSettingsScreen(api, partial(self._save_api_settings, original=api)))

    def action_configure_integrations(self) -> None:
        self.run_worker(self._configure_integrations(), exclusive=True, group="integrations")

    async def _configure_integrations(self) -> None:
        from .screens import IntegrationsScreen

        detected = await asyncio.to_thread(detect_integrations, self.integrations)
        desired = await self.push_screen_wait(
            IntegrationsScreen([status for _, status in detected])
        )
        if desired is None:
            return

        changes = [
            (integration, desired[status.id])
            for integration, status in detected
            if status.detected and status.id in desired and desired[status.id] != status.configured
        ]
        if not changes:
            self._set_status("No integration changes selected")
            return

        self._set_status("Applying integration changes…")

        def apply_all() -> list[tuple[str, str | None, str | None]]:
            outcomes: list[tuple[str, str | None, str | None]] = []
            for integration, enable in changes:
                try:
                    message = integration.configure() if enable else integration.unconfigure()
                except (OSError, RuntimeError, TypeError, ValueError) as error:
                    outcomes.append((integration.name, None, str(error)))
                else:
                    outcomes.append((integration.name, message, None))
            return outcomes

        outcomes = await asyncio.to_thread(apply_all)
        errors = 0
        for name, message, error in outcomes:
            if error is not None:
                errors += 1
                self.notify(f"{name}: {error}", severity="error")
            elif message is not None:
                self.notify(message)
        self.action_refresh_workspace()
        self._set_status("Integration setup finished with errors" if errors else "")

    def _save_api_settings(
        self,
        api: RewriteApiConfig,
        *,
        original: RewriteApiConfig | None = None,
    ) -> None:
        previous = (original or self.config.rewrite.api).to_dict()
        changes = {
            f"rewrite.api.{key}": value
            for key, value in api.to_dict().items()
            if value != previous[key]
        }
        saved = self.config_store.update(changes).rewrite.api
        self.config = replace(self.config, rewrite=replace(self.config.rewrite, api=saved))
        self.rewrite_defaults = replace(self.rewrite_defaults, api=saved)
        self.notify("API settings saved")

    def _reload_config_command(self) -> None:
        try:
            self._reload_config()
            self.action_refresh_workspace()
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not refresh: {error}", severity="error")
        else:
            self.notify("Config, Prompts, Skills, and file search refreshed")

    def _reload_config(self) -> RewriteConfig:
        previous_file_search = self.config.file_search
        config = self.config_store.reload()
        if config.skill_directories != self.config.skill_directories:
            self._skill_catalog = None
        self.config = config
        rewrite = config.rewrite
        current = self.rewrite_defaults
        target_language = (
            current.target_language
            if current.target_language in rewrite.target_languages
            else rewrite.default_target_language
        )
        self.rewrite_defaults = RewriteOptions(
            translate=current.translate,
            tidy=current.tidy,
            source_language=current.source_language,
            target_language=target_language,
            api=rewrite.api,
            system_prompt=rewrite.system_prompt,
            instructions=rewrite.instructions,
            prompt=rewrite.prompt,
        )
        if config.file_search != previous_file_search:
            self._invalidate_file_index()
        self.prompt_templates = load_prompt_templates(config.prompt_templates.directory)
        if self.theme != config.ui.theme:
            self.theme = config.ui.theme
        self._refresh_attachment_markers()
        return rewrite

    def _capture_text(self) -> None:
        if self._prompt_editor is not None:
            self.draft.text = self._prompt_editor.text

    def _set_status(self, message: str) -> None:
        self._status_override = message
        self._refresh_progress()

    def _render_attachment_table(self, counts: dict[str, int]) -> None:
        table = self.query_one("#attachments", DataTable)
        self._attachment_counts = counts
        table.clear()
        for row, attachment in enumerate(self.draft.attachments):
            table.add_row(
                attachment.display_path,
                f"×{counts.get(attachment.id, 0)}",
                key=attachment.id,
                height=2 if row + 1 < len(self.draft.attachments) else 1,
            )
            if attachment.id == self.selected_attachment_id:
                table.move_cursor(row=row, animate=False)
        self._update_attachments_title()

    def _refresh_attachment_table(self, text: str | None = None) -> None:
        if text is None:
            text = self._prompt_editor.text if self._prompt_editor is not None else self.draft.text
        counts = count_attachment_references(text, self.draft.attachments)
        self._render_attachment_table(counts)
        self._refresh_progress()

    def _refresh_attachment_markers(self) -> None:
        editor = self._prompt_editor
        if editor is None or not self.draft.attachments:
            return
        text, changed = refresh_attachment_editor_paths(
            editor.text,
            self.draft.attachments,
            self._project_root(),
            self.config.file_search.path_display,
        )
        if changed:
            editor.load_text(text)
            self.draft.text = text
            self._refresh_attachment_table(text)
            self._persist_draft()

    def _insert_token_at_cursor(self, token: str) -> None:
        editor = self.query_one("#prompt-editor", TextArea)
        row, column = editor.cursor_location
        line = editor.document.get_line(row)
        prefix = "" if column == 0 or line[column - 1].isspace() else " "
        suffix = "" if column < len(line) and line[column].isspace() else " "
        editor.insert(f"{prefix}{token}{suffix}")

    def _add_attachment(self, path: Path) -> None:
        self._add_paths((path,))

    def _add_paths(self, paths: Sequence[Path]) -> None:
        """Insert a batch as one editor operation and one draft write."""
        root = self._project_root()
        known = {item.source: item for item in self.draft.attachments}
        markers = {item.editor_token for item in known.values()}
        tokens: list[str] = []
        failures: list[str] = []
        for path in paths:
            try:
                source = path.expanduser().resolve(strict=True)
                if source not in known:
                    directory = source.is_dir()
                    if not directory and not source.is_file():
                        raise ValueError(f"Not a file or directory: {source}")
                    item = Attachment(
                        kind="directory"
                        if directory
                        else ("image" if looks_like_image(source) else "file"),
                        source_path=str(source),
                        editor_path=format_attachment_editor_path(
                            source,
                            root,
                            is_directory=directory,
                            path_display=self.config.file_search.path_display,
                        ),
                    )
                    if item.editor_token in markers:
                        raise ValueError(f"An attachment named {source.name!r} is already present")
                    known[source] = item
                    markers.add(item.editor_token)
                    self.draft.attachments.append(item)
                tokens.append(known[source].editor_token)
            except (OSError, RuntimeError, ValueError) as error:
                failures.append(str(error))
        if tokens:
            self._insert_token_at_cursor(" ".join(tokens))
            self._capture_text()
            self._refresh_attachment_table(self.draft.text)
            self._persist_draft()
        if failures:
            self.notify("\n".join(failures), severity="error")
        self.query_one("#prompt-editor", TextArea).focus()

    def _open_file_picker(self, *, replace: bool = False) -> None:
        from .screens import FileTreeScreen

        attachment_id = self.selected_attachment_id if replace else None
        if replace and not attachment_id:
            self.notify("Select an attachment first", severity="warning")
            return

        def apply(choice: FileChoice | None) -> None:
            if not choice:
                return
            if choice.folder is not None:
                self._set_folder(choice.folder)
            elif attachment_id:
                self._apply_replace_attachment(attachment_id, choice.paths[0])
            else:
                self._add_paths(choice.paths)

        self.screen.set_focus(self._prompt_editor)
        self.push_screen(FileTreeScreen(self._search_root(), replace=replace), apply)

    def _apply_replace_attachment(self, attachment_id: str, new_path: Path) -> None:
        try:
            self._replace_attachment(attachment_id, new_path)
        except (OSError, ValueError) as error:
            self.notify(str(error), severity="error")

    def _replace_attachment(self, attachment_id: str, new_path: Path) -> None:
        """Atomically replace all occurrences of one attachment across the entire prompt."""
        old = next((item for item in self.draft.attachments if item.id == attachment_id), None)
        if old is None:
            raise ValueError("Selected attachment no longer exists")
        source = new_path.expanduser().resolve(strict=True)
        if not source.is_file() and not source.is_dir():
            raise ValueError(f"Not a file or directory: {source}")
        if old.source == source:
            self.notify("Attachment unchanged")
            return

        editor = self.query_one("#prompt-editor", TextArea)
        previous_attachments = [replace(item) for item in self.draft.attachments]
        old_token = old.editor_token
        existing = next(
            (
                item
                for item in self.draft.attachments
                if item.id != attachment_id and item.source == source
            ),
            None,
        )
        if existing is not None:
            new_token = existing.editor_token
            self.draft.attachments = [
                item for item in self.draft.attachments if item.id != attachment_id
            ]
            target_attachment = existing
        else:
            kind = (
                "directory"
                if source.is_dir()
                else ("image" if looks_like_image(source) else "file")
            )
            new_editor_path = format_attachment_editor_path(
                source,
                self._project_root(),
                is_directory=kind == "directory",
                path_display=self.config.file_search.path_display,
            )
            if any(
                item.id != attachment_id and item.editor_token == f"@{new_editor_path}"
                for item in self.draft.attachments
            ):
                raise ValueError(f"An attachment named {source.name!r} is already present")
            old.kind = kind
            old.source_path = str(source)
            old.editor_path = new_editor_path
            new_token = old.editor_token
            target_attachment = old

        updated_text = replace_attachment_token(
            editor.text, previous_attachments, old_token, new_token
        )
        self.draft.text = updated_text
        editor.load_text(updated_text)
        self.selected_attachment_id = target_attachment.id
        self._refresh_attachment_table(updated_text)
        self._show_attachment_preview(target_attachment)
        self._persist_draft()
        editor.focus()

    def _insert_selected_attachment(self) -> None:
        if self.selected_attachment_id is None:
            self.notify("Select an attachment first", severity="warning")
            return
        attachment = next(
            (item for item in self.draft.attachments if item.id == self.selected_attachment_id),
            None,
        )
        if attachment is None:
            return
        self._insert_token_at_cursor(attachment.editor_token)
        self._capture_text()
        self._refresh_attachment_table(self.draft.text)
        self._persist_draft()
        self.query_one("#prompt-editor", TextArea).focus()

    def _project_root(self) -> Path:
        if self.editor_session is not None:
            return self.editor_session.cwd
        return Path.cwd().expanduser().resolve()

    def _search_root(self) -> Path:
        return self._folder_override or self._project_root()

    def _display_folder(self) -> None:
        folder = self._search_root()
        field = self.query_one(FolderInput)
        field.base = folder
        field.value = str(folder)
        field.tooltip = Text(f"{folder} · Tab to complete, Enter to apply, Esc to cancel")
        self.query_one("#reset-folder", Button).disabled = self._folder_override is None

    def action_edit_folder(self) -> None:
        field = self.query_one(FolderInput)
        field.focus()
        field.action_select_all()

    @on(FolderInput.Submitted, "#folder-path")
    def submit_folder(self) -> None:
        try:
            self._set_folder(self.query_one(FolderInput).resolve_folder())
        except (OSError, RuntimeError, ValueError) as error:
            self.notify(str(error), severity="warning")

    @on(events.DescendantBlur, "#folder-path")
    def cancel_folder_edit(self) -> None:
        self._display_folder()

    def _set_folder(self, folder: Path | None) -> None:
        self._folder_override = folder
        self._display_folder()
        self._completions.cancel_system_search()
        self._invalidate_file_index()
        if not self.is_headless:
            self._start_file_index_build(self._search_root())
        self._completions.update()
        self.query_one("#prompt-editor").focus()

    def _invalidate_file_index(self) -> None:
        self.workers.cancel_group(self, FILE_INDEX_WORKER_GROUP)
        self._file_index_root = None
        self._file_search_index = None
        self._file_index_building_root = None
        self._completions.clear_cache()

    @staticmethod
    def _build_scoped_index(root: Path, search: FileSearchConfig) -> FileSearchIndex:
        return FileSearchIndex.build(
            root,
            search_roots=search.search_roots,
            priority_directories=search.priority_directories,
            include_hidden=search.include_hidden,
            skipped_directories=search.skipped_directories,
            ignore_files=search.ignore_files,
            exclude_patterns=search.exclude_patterns,
            exclude_paths=search.exclude_paths,
            respect_gitignore=search.respect_gitignore,
            max_depth=search.max_depth,
            max_results=search.max_indexed_files,
            indexer=search.indexer,
        )

    def _start_file_index_build(self, root: Path) -> None:
        if self._file_index_building_root == root:
            return
        self._file_index_building_root = root
        search = self.config.file_search

        def build() -> None:
            worker = get_current_worker()
            index = self._build_scoped_index(root, search)
            if worker.is_cancelled:
                return
            try:
                self.call_from_thread(self._finish_file_index_build, root, index)
            except RuntimeError:
                pass

        self.run_worker(
            build,
            thread=True,
            exclusive=True,
            group=FILE_INDEX_WORKER_GROUP,
            exit_on_error=False,
        )

    def _finish_file_index_build(self, root: Path, index: FileSearchIndex) -> None:
        if self._file_index_building_root == root:
            self._file_index_building_root = None
        if self._search_root() != root:
            return
        self._file_index_root = root
        self._file_search_index = index
        if self._completions.context("file") is not None:
            self._completions.update_files()

    def _all_skills(self) -> tuple[Skill, ...]:
        if self._skill_catalog is None:
            self._skill_catalog = discover_local_skills(
                self._project_root(),
                global_dirs=self.config.skill_directories,
            )
        return self._skill_catalog

    def _available_skills(self) -> Sequence[Skill]:
        return [skill for skill in self._all_skills() if skill.user_invocable]

    def _insert_prompt_template(self, template: PromptTemplate | Skill) -> None:
        reference = template.token if isinstance(template, Skill) else template.reference
        editor = self.query_one("#prompt-editor", TextArea)
        if editor.selection.is_empty:
            row, column = editor.cursor_location
            line = editor.document.get_line(row)
            prefix = "" if column == 0 or line[column - 1].isspace() else " "
            suffix = "" if column < len(line) and line[column].isspace() else " "
            result = editor.insert(f"{prefix}{reference}{suffix}")
        else:
            result = editor.replace(
                reference,
                *sorted(editor.selection),
                maintain_selection_offset=False,
            )
        editor.move_cursor(result.end_location)
        editor.focus()

    async def _choose_prompt_template(self) -> None:
        from .screens import PromptTemplateScreen

        decision = await self.push_screen_wait(
            PromptTemplateScreen(
                self.prompt_templates,
                self.config.prompt_templates.directory,
                skills=self._all_skills(),
                open_folder=self._open_prompt_template_directory,
            )
        )
        if decision is None:
            return
        if decision.action == "expand":
            self._process_prompt_templates()
        elif decision.template is not None:
            self._insert_prompt_template(decision.template)

    def _process_prompt_templates(self) -> None:
        editor = self.query_one("#prompt-editor", TextArea)
        expanded, missing = expand_prompt_references(editor.text, self.prompt_templates)
        if missing:
            self.notify(f"Missing Prompt template: {', '.join(missing)}", severity="error")
            return
        if expanded == editor.text:
            self.notify("Add a Prompt template with /prompt: before expanding", severity="warning")
            return
        editor.load_text(expanded)
        editor.focus()
        self._capture_text()
        self._persist_draft()

    def _apply_split(self, viewport: Size) -> None:
        workspace = self.query_one("#workspace", Horizontal)
        editor = self.query_one(PromptPane)
        self.default_screen.set_class(viewport.height < 24, "compact-banner")
        self.default_screen.set_class(viewport.height >= 48, "tall-banner")
        stacked = uses_stacked_layout(viewport)
        if stacked != self._stacked:
            self._stacked = stacked
            self.default_screen.set_class(stacked, "stacked")
        if stacked:
            editor.styles.width = "1fr"
            editor.styles.height = f"{self._vertical_split * 100:.1f}%"
            self._sync_attachments_height()
            return

        # Resize events report the new viewport before the workspace is laid out.
        available_width = viewport.width - workspace.styles.gutter.width
        desired_width = round(available_width * self._horizontal_split)
        maximum_width = available_width - MIN_SIDE_PANE_WIDTH - WIDTH_HANDLE_SIZE
        editor.styles.width = min(desired_width, maximum_width)
        editor.styles.height = "1fr"
        self._sync_attachments_height()

    def _sync_attachments_height(self) -> None:
        attachments = self.query_one("#attachments", DataTable)
        if self._attachments_height is None:
            attachments.styles.height = None
            return
        side_height = self.query_one("#side-pane").size.height or self.size.height
        max_height = max(MIN_ATTACHMENTS_HEIGHT, side_height - MIN_PREVIEW_CHROME)
        attachments.styles.height = max(
            MIN_ATTACHMENTS_HEIGHT, min(max_height, self._attachments_height)
        )

    def _editing_scope(self) -> Draft:
        """Never give a partial operation attachments from outside the selection."""
        self._capture_text()
        editor = self.query_one("#prompt-editor", TextArea)
        if editor.selection.is_empty:
            return replace(self.draft, attachments=[replace(a) for a in self.draft.attachments])
        text = editor.selected_text
        counts = count_attachment_references(text, self.draft.attachments)
        return replace(
            self.draft,
            text=text,
            attachments=[replace(item) for item in self.draft.attachments if counts[item.id]],
        )

    def _serialize_current_draft(self, *, use_selection: bool = False) -> str:
        if use_selection:
            draft = self._editing_scope()
        else:
            self._capture_text()
            draft = self.draft
        if self.editor_session is not None:
            return self.editor_session.serialize(draft)
        return serialize_draft(draft, self._project_root())

    def action_copy_prompt(self) -> None:
        try:
            serialized = self._serialize_current_draft(use_selection=True)
        except (OSError, ValueError) as error:
            self.notify(str(error), severity="error")
            return
        if not serialized.strip():
            self.notify("The draft is empty", severity="warning")
            return
        if not copy_to_system_clipboard(serialized):
            self.copy_to_clipboard(serialized)
        self.query_one("#prompt-editor").focus()
        self.notify("Copied formatted text to clipboard.")

    def action_deliver(self) -> None:
        if self.editor_session is not None:
            try:
                serialized = self._serialize_current_draft()
                self.editor_session.write(serialized)
            except (OSError, ValueError) as error:
                self.notify(str(error), severity="error")
                return
            self.exit()
            return
        self.action_copy_prompt()

    def action_prompts(self) -> None:
        self.run_worker(self._choose_prompt_template(), exclusive=True, group="prompt-templates")

    def action_expand_prompts(self) -> None:
        self._process_prompt_templates()

    def action_rewrite(self) -> None:
        if any(worker.group == "rewrite" for worker in self.workers):
            return
        self.run_worker(self._rewrite(skip_config=False), exclusive=True, group="rewrite")

    def action_quick_rewrite(self) -> None:
        if any(worker.group == "rewrite" for worker in self.workers):
            return
        self.run_worker(self._rewrite(skip_config=True), exclusive=True, group="rewrite")

    def _get_shared_http_client(self, timeout_seconds: float) -> httpx.AsyncClient | None:
        if self.is_headless:
            return None
        if self._shared_http_client is None or self._shared_http_client.is_closed:
            self._shared_http_client = create_shared_http_client(timeout_seconds)
        return self._shared_http_client

    async def _rewrite(self, *, skip_config: bool = False) -> None:
        from .rewrite.screens import RewriteConfigScreen, RewriteReviewScreen

        editor = self.query_one(PromptTextArea)
        try:
            start, end = editor.rewrite_range(self.draft.attachments)
        except ValueError as error:
            self.notify(str(error), severity="warning")
            return
        scope = self._editing_scope()
        original_draft = self.draft
        original = self.draft.text
        if not scope.text.strip():
            self.notify("The selected text or draft is empty", severity="warning")
            return

        try:
            self._reload_config()
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not reload config: {error}", severity="warning")
        if editor.text != original:
            self.notify("Attachment paths changed. Select the text again.", severity="warning")
            return
        if skip_config:
            options = self.rewrite_defaults
        else:
            options = await self.push_screen_wait(
                RewriteConfigScreen(self.rewrite_defaults, self.config.rewrite)
            )
            if options is None:
                return
            self.rewrite_defaults = options

        rewrite_buttons = (
            self.query_one("#rewrite", Button),
            self.query_one("#quick-rewrite-btn", Button),
        )
        for btn in rewrite_buttons:
            btn.disabled = True
        session: RewriteSession | None = None
        try:
            http_client = self._get_shared_http_client(options.api.timeout_seconds)
            session = RewriteSession(scope, options, http_client=http_client)

            def make_stream_status(prefix: str) -> Callable[[str], None] | None:
                if self.is_headless:
                    return None
                started = time.monotonic()
                total_chars = 0
                last_update = 0.0

                def on_delta(chunk: str) -> None:
                    nonlocal total_chars, last_update
                    total_chars += len(chunk)
                    now = time.monotonic()
                    if now - last_update >= 0.08:
                        last_update = now
                        self._set_status(f"{prefix} ({now - started:.1f}s · {total_chars} chars)")

                return on_delta

            self._set_status(f"Transforming with {options.api.model}…")
            candidate = await session.transform(
                scope.text,
                on_delta=make_stream_status(f"Streaming from {options.api.model}"),
            )
            while True:
                decision = await self.push_screen_wait(RewriteReviewScreen(candidate))
                if decision.action == "reject":
                    return
                if decision.action == "accept":
                    try:
                        session.protector.protect(decision.text)
                    except PlaceholderIntegrityError as error:
                        self.notify(str(error), severity="error")
                        candidate = decision.text
                        continue
                    if self.draft is not original_draft or editor.text != original:
                        self.notify(
                            "Draft changed during rewrite. No edits applied.", severity="warning"
                        )
                        return
                    result = editor.replace(
                        decision.text, start, end, maintain_selection_offset=False
                    )
                    editor.move_cursor(result.end_location)
                    editor.focus()
                    self._capture_text()
                    self._refresh_attachment_table(self.draft.text)
                    self._persist_draft()
                    self.notify("Rewrite applied.")
                    return

                self._set_status("Applying revision feedback with conversation history…")
                try:
                    candidate = await session.revise(
                        decision.text,
                        decision.feedback,
                        on_delta=make_stream_status(f"Revising with {options.api.model}"),
                    )
                except (RewriteApiError, PlaceholderIntegrityError) as error:
                    self.notify(str(error), severity="error")
                    candidate = decision.text
        except (
            OSError,
            RewriteApiError,
            PlaceholderIntegrityError,
            TimeoutError,
            ValueError,
        ) as error:
            self.notify(str(error), severity="error")
        finally:
            if session is not None:
                await session.close()
            for btn in rewrite_buttons:
                btn.disabled = False
            self._set_status("")

    def action_choose_file(self) -> None:
        self._open_file_picker()

    def action_refresh_workspace(self) -> None:
        self._completions.cancel_system_search()
        self.prompt_templates = load_prompt_templates(self.config.prompt_templates.directory)
        self._invalidate_file_index()
        self._skill_catalog = None
        self._display_folder()
        self._refresh_attachment_markers()
        if not self.is_headless:
            self._start_file_index_build(self._search_root())
        self._completions.update()

    @on(TextArea.SelectionChanged, "#prompt-editor")
    def selection_changed(self, event: TextArea.SelectionChanged) -> None:
        selected = not event.selection.is_empty
        actions = self.query_one("#actions")
        if actions.has_class("selecting") != selected:
            if selected:
                self._completions.hide()
            actions.set_class(selected, "selecting")
            actions.scroll_home(animate=False)

    def _delete_selection(self) -> None:
        editor = self.query_one("#prompt-editor", TextArea)
        if editor.selection.is_empty:
            return
        editor.delete(*sorted(editor.selection), maintain_selection_offset=False)
        self._capture_text()
        self._reconcile_attachments(self.draft.text)
        self._persist_draft()
        self._refresh_progress()
        editor.focus()

    @on(DragHandle.Dragged)
    def divider_dragged(self, event: DragHandle.Dragged) -> None:
        workspace = self.query_one("#workspace", Horizontal)
        if event.handle.id == "tabs-handle":
            editor = self.query_one(PromptPane)
            if not editor.has_class("roomy"):
                return
            prompt_region = self.query_one("#prompt-region")
            max_width = max(
                MIN_TABS_WIDTH,
                min(MAX_TABS_WIDTH, prompt_region.size.width - MIN_WRITING_WIDTH),
            )
            desired = round(event.screen_x - prompt_region.region.x)
            editor.tabs_width = max(MIN_TABS_WIDTH, min(max_width, desired))
            editor.sync_tabs_width(True)
            return
        if event.handle.id == "attachments-handle":
            attachments = self.query_one("#attachments", DataTable)
            side_pane = self.query_one("#side-pane")
            max_height = max(MIN_ATTACHMENTS_HEIGHT, side_pane.size.height - MIN_PREVIEW_CHROME)
            desired = round(event.screen_y - attachments.region.y)
            self._attachments_height = max(MIN_ATTACHMENTS_HEIGHT, min(max_height, desired))
            attachments.styles.height = self._attachments_height
            return
        if self._stacked:
            position = event.screen_y - workspace.region.y
            self._vertical_split = min(0.8, max(0.35, position / workspace.size.height))
        else:
            position = event.screen_x - workspace.region.x
            self._horizontal_split = min(0.82, max(0.5, position / workspace.size.width))
        self._apply_split(self.size)

    @on(TextArea.Changed, "#prompt-editor")
    def prompt_changed(self, event: TextArea.Changed) -> None:
        if not self.draft.title:
            tabs = self.query("DraftTab.current")
            if tabs:
                tabs.first(DraftTab).set_caption("", event.text_area.document.get_line(0))
        if self.draft.attachments:
            self._reconcile_and_sync_lines(event.text_area.document.lines)
        self._completions.update()
        self._refresh_progress()

    @on(OptionList.OptionSelected, "#prompt-completions")
    def completion_selected(self, event: OptionList.OptionSelected) -> None:
        self._completions.accept(event.option_index)

    @on(DataTable.RowHighlighted, "#attachments")
    def attachment_highlighted(self, event: DataTable.RowHighlighted) -> None:
        attachment_id = str(event.row_key.value)
        self.selected_attachment_id = attachment_id
        attachment = next(
            (item for item in self.draft.attachments if item.id == attachment_id),
            None,
        )
        self._show_attachment_preview(attachment)

    @on(DataTable.RowSelected, "#attachments")
    def attachment_selected(self, event: DataTable.RowSelected) -> None:
        self.selected_attachment_id = str(event.row_key.value)
        self._insert_selected_attachment()

    @on(Button.Pressed)
    def button_pressed(self, event: Button.Pressed) -> None:
        if isinstance(event.button, DraftTab):
            self._switch_draft(event.button.index)
            return
        if isinstance(event.button, TabMenuButton):
            self.action_tab_options(event.button.index)
            return
        match event.button.id:
            case "new-draft":
                self.action_new_draft()
            case "settings-menu":
                self.action_settings()
            case "browse-files":
                self._open_file_picker()
            case "reset-folder":
                self._set_folder(None)
            case "help":
                self.action_help()
            case "select-all":
                editor = self.query_one("#prompt-editor", TextArea)
                editor.focus()
                editor.select_all()
            case "prompts":
                self.action_prompts()
            case "deliver":
                self.action_deliver()
            case "copy":
                self.action_copy_prompt()
            case "rewrite" | "quick-rewrite-btn":
                self.action_rewrite()
            case "delete":
                self._delete_selection()
            case "refresh-workspace":
                self.action_refresh_workspace()
            case "insert-attachment":
                self._insert_selected_attachment()
            case "replace-attachment":
                self._open_file_picker(replace=True)
            case "remove-attachment":
                self._remove_selected_attachment()

    def _show_attachment_preview(self, attachment: Attachment | None) -> None:
        text_preview = self.query_one("#text-preview", TextArea)
        path = self.query_one("#preview-path", Static)
        message = self._preview
        if text_preview.display:
            text_preview.clear()
            text_preview.display = False

        path.display = attachment is not None
        if attachment is not None:
            path.update(attachment.display_path)
            if attachment.kind == "image" and attachment.source.is_file():
                message.display = True
                message.show_image(attachment.source)
                return

        message.clear_image()
        if attachment is None:
            message.display = True
            message.update(EMPTY_PREVIEW_TEXT)
            return

        if attachment.source.is_dir():
            message.display = True
            message.update("Directory preview unavailable")
            return

        try:
            preview = read_text_preview(attachment.source)
        except OSError as error:
            preview = None
            unavailable = str(error)
        else:
            unavailable = "Binary file preview unavailable"

        if preview is not None:
            text_preview.load_text(preview)
            text_preview.display = True
            message.display = False
        else:
            message.display = True
            message.update(unavailable)

    def _reset_attachment_preview(self) -> None:
        self._show_attachment_preview(None)

    def _apply_reconciled_counts(self, counts: dict[str, int]) -> list[Attachment]:
        removed = [item for item in self.draft.attachments if counts.get(item.id, 0) == 0]
        if removed:
            removed_ids = {item.id for item in removed}
            self.draft.attachments = [
                item for item in self.draft.attachments if item.id not in removed_ids
            ]
            counts = {k: v for k, v in counts.items() if k not in removed_ids}
            if self.selected_attachment_id in removed_ids:
                self.selected_attachment_id = None
                self._reset_attachment_preview()
        if removed or counts != self._attachment_counts:
            self._render_attachment_table(counts)
        return removed

    def _reconcile_and_sync_lines(self, lines: Sequence[str]) -> list[Attachment]:
        counts = count_attachment_references_lines(lines, self.draft.attachments)
        return self._apply_reconciled_counts(counts)

    def _reconcile_attachments(self, text: str) -> list[Attachment]:
        counts = count_attachment_references(text, self.draft.attachments)
        return self._apply_reconciled_counts(counts)

    def _remove_selected_attachment(self) -> None:
        if self.selected_attachment_id is None:
            self.notify("Select an attachment first", severity="warning")
            return
        removed = next(
            (item for item in self.draft.attachments if item.id == self.selected_attachment_id),
            None,
        )
        if removed is None:
            return

        previous_attachments = list(self.draft.attachments)
        self.draft.attachments = [
            item for item in self.draft.attachments if item.id != self.selected_attachment_id
        ]
        editor = self.query_one("#prompt-editor", TextArea)
        text = remove_token_occurrences(editor.text, removed.editor_token, previous_attachments)
        self.draft.text = text
        editor.load_text(text)
        self.selected_attachment_id = None
        self._refresh_attachment_table(text)
        self._reset_attachment_preview()
        self._persist_draft()
        editor.focus()
