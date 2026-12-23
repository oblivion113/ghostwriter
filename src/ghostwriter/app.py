from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.document._document_navigator import DocumentNavigator
from textual.events import Resize
from textual.geometry import Size
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.timer import Timer
from textual.widgets import (
    Button,
    DataTable,
    Label,
    OptionList,
    Select,
    Static,
    TextArea,
)
from textual.widgets.option_list import Option
from textual.widgets.text_area import Selection, TextAreaTheme
from textual.worker import get_current_worker

from .clipboard import copy_to_system_clipboard
from .completions import (
    SLASH_COMPLETIONS,
    CompletionContext,
    CompletionKind,
    NamedCompletion,
    SlashCompletion,
    filter_named_completions,
    find_completion_context,
)
from .config import (
    UI_THEMES,
    ConfigStore,
    FileSearchConfig,
    RewriteApiConfig,
    RewriteConfig,
    open_config_file,
    open_desktop_path,
)
from .editor_target import EditorTargetProvider, discover_local_skills
from .file_screens import FileChoice, FileTreeScreen, FolderInput
from .files import (
    FileCompletion,
    FileSearchIndex,
    can_search_system_files,
    find_file_completions,
    find_system_file_completions,
    looks_like_image,
    read_text_preview,
)
from .integration_screens import IntegrationsScreen
from .integrations import HarnessIntegration, default_integrations, detect_integrations
from .layout import uses_stacked_layout
from .model import (
    Attachment,
    Draft,
    count_attachment_references,
    format_attachment_editor_path,
    refresh_attachment_editor_paths,
    serialize_draft,
)
from .pi import PiBridgeClient
from .prompt_screens import FolderSettingsScreen, PromptTemplateScreen
from .prompt_templates import (
    PROMPT_REFERENCE_PATTERN,
    PromptTemplate,
    expand_prompt_references,
    load_prompt_templates,
)
from .rewrite import (
    PlaceholderIntegrityError,
    RewriteApiError,
    RewriteOptions,
    RewriteSession,
    create_shared_http_client,
)
from .rewrite.screens import RewriteConfigScreen, RewriteReviewScreen
from .rewrite.settings import ApiSettingsScreen
from .settings_screens import KeymapScreen, SettingsMenu
from .storage import DraftStore, clear_legacy_image_cache
from .targets import Skill, Target, TargetProvider
from .wrapping import NaturalWrappedDocument

if TYPE_CHECKING:
    import httpx

SKILL_TOKEN_PATTERN = re.compile(r"(?<!\S)/skill:[a-z0-9-]+(?=$|\s)")
MAX_SYSTEM_COMPLETION_CACHE = 128
SYSTEM_COMPLETION_DEBOUNCE = 0.12
SYSTEM_COMPLETION_WORKER_GROUP = "system-file-completion"
FILE_INDEX_WORKER_GROUP = "file-index-build"
MIN_SIDE_PANE_WIDTH = 30
WIDTH_HANDLE_SIZE = 1


def _remove_token_occurrences(text: str, token: str) -> str:
    """Remove every occurrence of an inline token while preserving line breaks."""
    if not token or token not in text:
        return text
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        ending = ""
        body = line
        if body.endswith("\r\n"):
            ending = "\r\n"
            body = body[:-2]
        elif body.endswith(("\n", "\r")):
            ending = body[-1]
            body = body[:-1]
        if token in body:
            updated = body.replace(token, "")
            # Collapse double horizontal spaces introduced where an inline token was deleted.
            updated = re.sub(r"(?<=\S) {2,}", " ", updated)
            updated = re.sub(r"^ (?=\S)", "", updated) if body.startswith(token) else updated
            body = updated
        lines.append(body + ending)
    return "".join(lines)


class DragHandle(Static):
    class Dragged(Message):
        def __init__(self, handle: DragHandle, screen_x: float, screen_y: float) -> None:
            super().__init__()
            self.handle = handle
            self.screen_x = screen_x
            self.screen_y = screen_y

        @property
        def control(self) -> DragHandle:
            return self.handle

    def __init__(self, *, id: str) -> None:
        super().__init__("", id=id)
        self._dragging = False

    def render(self) -> str:
        horizontal = self.id == "height-handle" or self.screen.has_class("stacked")
        if horizontal:
            return "─" * self.size.width
        return "\n".join("│" for _ in range(self.size.height))

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        self._dragging = True
        self.capture_mouse()
        event.stop()
        event.prevent_default()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        self.post_message(self.Dragged(self, event.screen_x, event.screen_y))
        event.stop()
        event.prevent_default()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if not self._dragging:
            return
        self._dragging = False
        self.release_mouse()
        event.stop()
        event.prevent_default()


class PromptPane(Vertical):
    """Size the prompt against the pane Textual actually laid out."""

    def __init__(self) -> None:
        super().__init__(id="editor-pane")
        self.prompt_split = 1.0

    def on_resize(self, event: Resize) -> None:
        self.resize_prompt(event.size.height)

    def resize_prompt(self, height: int) -> None:
        prompt = self.query_one("#prompt-region", Vertical)
        self.set_class(height < 17, "short")
        self.set_class(self.size.width < 72, "narrow")
        reserved = 6 if height < 17 else 8
        prompt.styles.height = max(3, min(int(height * self.prompt_split), height - reserved))


class PromptTextArea(TextArea):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+a,super+a", "select_all", "Select all"),
        Binding("f9", "select_paragraph", "Select paragraph"),
    ]

    def action_select_paragraph(self) -> None:
        lines = self.document.lines
        first = last = self.cursor_location[0]
        if not lines[first].strip():
            return
        while first and lines[first - 1].strip():
            first -= 1
        while last + 1 < len(lines) and lines[last + 1].strip():
            last += 1
        self.selection = Selection((first, 0), (last, len(lines[last])))
        self.record_cursor_width()

    def rewrite_range(self, attachments: Sequence[Attachment]) -> Selection:
        """Return the exact range to replace, rejecting partial attachment markers."""
        if self.selection.is_empty:
            row = self.document.line_count - 1
            return Selection((0, 0), (row, len(self.document.get_line(row))))
        for row, column in self.selection:
            line = self.document.get_line(row)
            for attachment in attachments:
                token = attachment.editor_token
                offset = line.find(token, max(0, column - len(token) + 1))
                if 0 <= offset < column:
                    raise ValueError("Select the complete attachment marker to rewrite it.")
        return Selection(*sorted(self.selection))

    def action_copy(self) -> None:
        text = self.selected_text
        if text:
            self.app.copy_to_clipboard(text)
            copy_to_system_clipboard(text)

    COMPONENT_CLASSES = TextArea.COMPONENT_CLASSES | {
        "prompt-attachment",
        "prompt-skill",
        "prompt-template",
    }

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        theme = TextAreaTheme(
            "ghostwriter",
            cursor_line_style=Style(bgcolor="#1d2126"),
        )
        self.register_theme(theme)
        self.theme = theme.name
        self._style_cache_theme: str | None = None
        self._attachment_style: Style | None = None
        self._skill_style: Style | None = None
        self._template_style: Style | None = None

    def _set_document(self, text: str, language: str | None) -> None:
        super()._set_document(text, language)
        self.wrapped_document = NaturalWrappedDocument(
            self.document,
            tab_width=self.indent_width,
        )
        self.navigator = DocumentNavigator(self.wrapped_document)
        self._rewrap_and_refresh_virtual_size()

    def _token_styles(self, app: GhostwriterApp) -> tuple[Style, Style, Style]:
        if self._style_cache_theme != app.theme or self._attachment_style is None:
            self._attachment_style = self.get_component_rich_style("prompt-attachment")
            self._skill_style = self.get_component_rich_style("prompt-skill")
            self._template_style = self.get_component_rich_style("prompt-template")
            self._style_cache_theme = app.theme
        return self._attachment_style, self._skill_style, self._template_style  # type: ignore[return-value]

    def get_line(self, line_index: int) -> Text:
        line = super().get_line(line_index)
        plain = line.plain
        if "@" not in plain and "/" not in plain:
            return line
        app = self.app
        if not isinstance(app, GhostwriterApp):
            return line
        attachment_style, skill_style, template_style = self._token_styles(app)
        if "@" in plain and app.draft.attachments:
            for attachment in app.draft.attachments:
                token = attachment.editor_token
                start = 0
                while (index := plain.find(token, start)) >= 0:
                    line.stylize(attachment_style, index, index + len(token))
                    start = index + len(token)

        if "/" in plain:
            if "/skill:" in plain:
                for match in SKILL_TOKEN_PATTERN.finditer(plain):
                    line.stylize(skill_style, match.start(), match.end())
            if "/prompt:" in plain:
                for match in PROMPT_REFERENCE_PATTERN.finditer(plain):
                    line.stylize(template_style, match.start(), match.end())
        return line

    def _on_key(self, event: events.Key) -> None:
        app = self.app
        if isinstance(app, GhostwriterApp) and app._handle_completion_key(event.key):
            event.stop()
            event.prevent_default()


class GhostwriterApp(App[None]):
    TITLE = ""
    SUB_TITLE = ""
    ENABLE_COMMAND_PALETTE = False
    SUSPENDED_SCREEN_CLASS = "ghostwriter-suspended"
    NO_TARGET_ID = "__no-active-session__"
    NO_TARGET_LABEL = "No active session"
    CSS_PATH = "ghostwriter.tcss"
    COMFORTABLE_THEMES = frozenset(UI_THEMES)

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "inject", "Inject / Return", priority=True),
        Binding("f1", "help", "Help"),
        Binding("f5", "copy_prompt", "Copy selection or prompt (formatted)"),
        Binding("ctrl+o", "choose_file", "File tree"),
        Binding("ctrl+g", "edit_folder", "Edit Files folder"),
        Binding("ctrl+b", "prompts", "Skills & Prompts"),
        Binding("ctrl+r", "refresh_targets", "Refresh"),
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
        target_providers: Sequence[TargetProvider] | None = None,
        integrations: Sequence[HarnessIntegration] | None = None,
    ) -> None:
        super().__init__()
        for theme_name in set(self.available_themes) - self.COMFORTABLE_THEMES:
            self.unregister_theme(theme_name)
        self.edit_path = edit_path.expanduser() if edit_path is not None else None
        self.edit_caller = edit_caller
        self.store = DraftStore()
        self.config_store = config_store or ConfigStore()
        self.draft = self._load_initial_draft()
        self.config = self.config_store.load()
        self.theme = self.config.ui.theme
        self.target_providers: tuple[TargetProvider, ...]
        if target_providers is not None:
            self.target_providers = tuple(target_providers)
        elif self.edit_path is not None:
            self.target_providers = (
                EditorTargetProvider(
                    self.edit_path, caller=self.edit_caller, include_global_skills=False
                ),
            )
        else:
            self.target_providers = (PiBridgeClient(),)
        self.integrations = (
            tuple(integrations) if integrations is not None else default_integrations()
        )
        self.targets: dict[str, Target] = {}
        self.selected_target_id: str | None = None
        self.selected_attachment_id: str | None = None
        self.initial_paths = initial_paths or []
        self._prompt_editor: PromptTextArea | None = None
        self._image_preview: Any | None = None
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
        self._completion_candidates: list[FileCompletion | NamedCompletion] = []
        self._completion_kind: CompletionKind | None = None
        self._folder_override: Path | None = None
        self._file_index_root: Path | None = None
        self._file_index: list[str] = []
        self._file_search_index: FileSearchIndex | None = None
        self._file_index_building_root: Path | None = None
        self._system_completion_cache: dict[tuple[Path, str], list[FileCompletion]] = {}
        self._system_completion_timer: Timer | None = None
        self._skill_catalog: tuple[Skill, ...] | None = None
        self._attachment_counts: dict[str, int] = {}
        self._stacked = False
        self._horizontal_split = 0.74
        self._vertical_split = 0.52

    def _load_initial_draft(self) -> Draft:
        if self.edit_path is None:
            return self.store.load()
        try:
            content = self.edit_path.read_text(encoding="utf-8")
        except OSError:
            content = ""
        return Draft(text=content)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        if action in {
            "inject",
            "copy_prompt",
            "choose_file",
            "refresh_targets",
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
        """List Ghostwriter's settings without Textual's widget layout commands."""
        yield SystemCommand(
            "Customize folders",
            "Change the Prompt folder and global Skill folders",
            self.action_configure_folders,
        )
        yield SystemCommand("Theme", "Change the interface colors", self.search_themes)
        yield SystemCommand(
            "Configure rewrite API",
            "Set the API key, base URL, and model",
            self.action_configure_api,
        )
        yield SystemCommand(
            "Configure integrations",
            "Set up Pi or Antigravity CLI",
            self.action_configure_integrations,
        )
        yield SystemCommand(
            "Open config",
            "Open Ghostwriter's configuration file in the default editor",
            self._open_config_command,
        )
        yield SystemCommand(
            "Refresh",
            "Reload config, targets, Prompts, Skills, and file search",
            self._reload_config_command,
        )
        yield SystemCommand("Quit", "Exit Ghostwriter", self.action_quit)

    def action_help(self) -> None:
        self.screen.set_focus(self._prompt_editor)
        self.push_screen(KeymapScreen(self.screen))

    def action_configure_folders(self) -> None:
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
        if isinstance(self.screen, ModalScreen):
            return
        self.screen.set_focus(self._prompt_editor)
        self.push_screen(SettingsMenu("Settings", self.get_system_commands(self.screen)))

    def search_themes(self) -> None:
        names = sorted(self.available_themes, key=lambda name: (name != self.theme, name))
        commands = (
            SystemCommand(
                name,
                "Current theme" if name == self.theme else "",
                partial(setattr, self, "theme", name),
            )
            for name in names
        )
        self.push_screen(SettingsMenu("Theme", commands, back=True))

    def compose(self) -> ComposeResult:
        primary_label = "Return" if self.edit_path is not None else "Inject"
        primary_tooltip = (
            "Write formatted prompt back to the edited file and exit (Ctrl+Enter)"
            if self.edit_path is not None
            else "Replace the target's unsent input (Ctrl+Enter)"
        )
        with Horizontal(id="workspace"):
            with PromptPane():
                with Horizontal(id="prompt-header"):
                    yield Label("PROMPT", classes="section-title")
                    yield Static("", id="progress", markup=False)
                with Vertical(id="prompt-region"):
                    yield PromptTextArea(
                        self.draft.text,
                        id="prompt-editor",
                        soft_wrap=True,
                        show_line_numbers=False,
                        placeholder="Compose here; type @ for files or / for Skills and Prompts…",
                    )
                    yield OptionList(id="prompt-completions", markup=False, compact=True)
                yield DragHandle(id="height-handle")
                with HorizontalScroll(id="actions", can_focus=False):
                    yield Button(
                        "All",
                        id="select-all",
                        classes="tool-button",
                        compact=True,
                        flat=True,
                        tooltip="Select all (Ctrl+A or F7)",
                    )
                    for key, label, hint in (
                        ("copy", "Copy", "Copy formatted selection (F5)"),
                        ("rewrite", "Rewrite", "Rewrite selection (F4); quick rewrite (F8)"),
                        ("delete", "Delete", "Delete selection, not source files"),
                    ):
                        yield Button(
                            label,
                            id=key,
                            classes="tool-button selection-action",
                            compact=True,
                            flat=True,
                            tooltip=hint,
                        )
                    yield Button(
                        "Skills & Prompts",
                        id="prompts",
                        classes="tool-button",
                        compact=True,
                        flat=True,
                        tooltip="Browse Skills & Prompts (Ctrl+B)",
                    )
                    with Horizontal(id="utility-actions"):
                        yield Button(
                            "Help",
                            id="help",
                            classes="tool-button",
                            compact=True,
                            flat=True,
                            tooltip="Keyboard shortcuts (F1)",
                        )
                        yield Button(
                            "Settings",
                            id="settings-menu",
                            classes="tool-button",
                            compact=True,
                            flat=True,
                            tooltip="Open Settings (F2)",
                        )
                        yield Button(
                            primary_label,
                            id="inject",
                            classes="tool-button primary-action",
                            compact=True,
                            flat=True,
                            tooltip=primary_tooltip,
                        )
                with Vertical(id="files-panel"):
                    yield Label("FILES", id="folder-name", classes="section-title", markup=False)
                    with Horizontal(id="folder-row"):
                        yield FolderInput(Path.cwd())
                        yield Button(
                            "Tree",
                            id="browse-files",
                            classes="tool-button",
                            compact=True,
                            flat=True,
                            tooltip="Choose folder or insert files (Ctrl+O)",
                        )
                        yield Button(
                            "↺",
                            id="reset-folder",
                            classes="tool-button icon-button",
                            compact=True,
                            flat=True,
                            tooltip="Follow target folder",
                        )
            yield DragHandle(id="width-handle")
            with VerticalScroll(id="side-pane"):
                yield Label("TARGET SESSION", classes="section-title")
                with Horizontal(id="target-row"):
                    yield Select(
                        [(self.NO_TARGET_LABEL, self.NO_TARGET_ID)],
                        value=self.NO_TARGET_ID,
                        allow_blank=False,
                        id="target",
                        compact=True,
                        disabled=True,
                    )
                    yield Button(
                        "↻",
                        id="refresh-targets",
                        classes="tool-button icon-button",
                        compact=True,
                        flat=True,
                        tooltip="Refresh target sessions, Skills, and files (Ctrl+R)",
                    )
                yield Label("ATTACHMENTS", classes="section-title")
                yield DataTable(id="attachments", cursor_type="row")
                with Horizontal(id="attachment-actions"):
                    yield Button(
                        "Insert",
                        id="insert-attachment",
                        classes="tool-button",
                        compact=True,
                        flat=True,
                        tooltip="Insert another reference to the selected attachment at cursor",
                    )
                    yield Button(
                        "Replace",
                        id="replace-attachment",
                        classes="tool-button",
                        compact=True,
                        flat=True,
                        tooltip="Replace every reference to the selected attachment with another file",
                    )
                    yield Button(
                        "Remove",
                        id="remove-attachment",
                        classes="tool-button",
                        compact=True,
                        flat=True,
                        tooltip="Remove selected attachment and all of its references",
                    )
                yield Label("PREVIEW", classes="section-title")
                yield Static("", id="preview-path", markup=False)
                yield Static("Select an attachment", id="preview-message", markup=False)
                yield TextArea(
                    "",
                    id="text-preview",
                    read_only=True,
                    soft_wrap=False,
                    show_line_numbers=False,
                )

    def on_resize(self, event: Resize) -> None:
        self._apply_split(event.size)

    def on_mount(self) -> None:
        self.theme_changed_signal.subscribe(self, self._persist_theme, immediate=True)
        self._prompt_editor = self.query_one(PromptTextArea)
        table = self.query_one("#attachments", DataTable)
        table.add_column("Attachment")
        table.add_column("Refs")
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
        self.action_refresh_targets()
        if not self.is_headless:
            self.run_worker(self._clear_legacy_image_cache(), group="cache-cleanup")
        if self.initial_paths:
            self._add_paths(self.initial_paths)
        self.query_one("#prompt-editor", TextArea).focus()

    async def on_unmount(self) -> None:
        self._capture_text()
        if self.edit_path is None:
            self.store.save(self.draft)
        if self._shared_http_client is not None:
            await self._shared_http_client.aclose()
            self._shared_http_client = None

    def _persist_draft(self) -> None:
        if self.edit_path is None:
            self.store.save(self.draft)

    async def _clear_legacy_image_cache(self) -> None:
        await asyncio.to_thread(clear_legacy_image_cache)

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
        try:
            api = self.config_store.reload().rewrite.api
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not read API settings: {error}", severity="error")
            return
        self.push_screen(ApiSettingsScreen(api, partial(self._save_api_settings, original=api)))

    def action_configure_integrations(self) -> None:
        self.run_worker(
            self._configure_integrations(),
            exclusive=True,
            group="integrations",
        )

    async def _configure_integrations(self) -> None:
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
        self.action_refresh_targets()
        self._set_status(
            "Integration setup finished with errors" if errors else "Integrations updated"
        )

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

    def _refresh_application(self) -> None:
        self._reload_config()
        self.action_refresh_targets()

    def _reload_config_command(self) -> None:
        try:
            self._refresh_application()
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not refresh: {error}", severity="error")
        else:
            self.notify("Config, targets, Prompts, Skills, and file search refreshed")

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

    def _persist_theme(self, theme: Theme) -> None:
        if theme.name == self.config.ui.theme:
            return
        try:
            updated = self.config_store.update({"ui.theme": theme.name})
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not save theme: {error}", severity="warning")
        else:
            self.config = replace(self.config, ui=updated.ui)

    def _capture_text(self) -> None:
        if self._prompt_editor is not None:
            self.draft.text = self._prompt_editor.text

    def _set_status(self, message: str) -> None:
        self.query_one("#progress", Static).update(message)

    def _write_edit_file(self, serialized: str) -> None:
        assert self.edit_path is not None
        self.edit_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.edit_path.with_name(f".{self.edit_path.name}.ghostwriter-tmp")
        temporary.write_text(serialized, encoding="utf-8")
        temporary.replace(self.edit_path)

    def _refresh_attachment_table(self, text: str | None = None) -> None:
        table = self.query_one("#attachments", DataTable)
        if text is None:
            text = self._prompt_editor.text if self._prompt_editor is not None else self.draft.text
        counts = count_attachment_references(text, self.draft.attachments)
        self._attachment_counts = counts
        table.clear()
        for attachment in self.draft.attachments:
            count = counts.get(attachment.id, 0)
            table.add_row(attachment.display_path, f"×{count}", key=attachment.id)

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

        updated_text = editor.text.replace(old_token, new_token)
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
        target = self._selected_target()
        root = target.cwd if target is not None else Path.cwd()
        return root.expanduser().resolve()

    def _search_root(self) -> Path:
        return self._folder_override or self._project_root()

    def _display_folder(self) -> None:
        folder = self._search_root()
        field = self.query_one(FolderInput)
        field.base = folder
        field.value = str(folder)
        field.tooltip = Text(f"{folder} · Tab to complete, Enter to apply, Esc to cancel")
        title = Text("FILES   ")
        title.append(folder.name or folder.anchor, style="#d7dbe2")
        self.query_one("#folder-name", Label).update(title)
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
        self._cancel_system_completion_search()
        self._invalidate_file_index()
        if not self.is_headless:
            self._start_file_index_build(self._search_root())
        self._update_completions()
        self.query_one("#prompt-editor").focus()

    def _invalidate_file_index(self) -> None:
        self.workers.cancel_group(self, FILE_INDEX_WORKER_GROUP)
        self._file_index_root = None
        self._file_index = []
        self._file_search_index = None
        self._file_index_building_root = None
        self._system_completion_cache.clear()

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

    def _finish_file_index_build(
        self,
        root: Path,
        index: FileSearchIndex,
    ) -> None:
        if self._file_index_building_root == root:
            self._file_index_building_root = None
        if self._search_root() != root:
            return
        self._file_index_root = root
        self._file_search_index = index
        self._file_index = index.labels
        if self._completion_context("file") is not None:
            self._update_file_completions()

    def _completion_context(self, kind: CompletionKind) -> CompletionContext | None:
        editor = self.query_one("#prompt-editor", TextArea)
        row, column = editor.cursor_location
        if not editor.selection.is_empty or row >= editor.document.line_count:
            return None
        return find_completion_context(
            kind,
            editor.document.get_line(row),
            row,
            column,
        )

    def _update_completions(self) -> None:
        if self._completion_context("slash") is not None:
            self._cancel_system_completion_search()
            self._update_slash_completions()
        elif self._completion_context("skill") is not None:
            self._cancel_system_completion_search()
            self._update_skill_completions()
        elif self._completion_context("template") is not None:
            self._cancel_system_completion_search()
            self._update_template_completions()
        else:
            self._update_file_completions()

    def _cancel_system_completion_search(self) -> None:
        if self._system_completion_timer is not None:
            self._system_completion_timer.stop()
            self._system_completion_timer = None
        self.workers.cancel_group(self, SYSTEM_COMPLETION_WORKER_GROUP)

    def _update_file_completions(self) -> None:
        self._cancel_system_completion_search()
        context = self._completion_context("file")
        if context is None:
            self._hide_completions()
            return
        query = context.query
        if any(attachment.editor_token == f"@{query}" for attachment in self.draft.attachments):
            self._hide_completions()
            return

        root = self._search_root()
        search = self.config.file_search
        search_system = search.system_search and can_search_system_files(query)
        project_limit = 8 if search_system else 12

        if self._file_index_root != root:
            if self.is_headless:
                index = self._build_scoped_index(root, search)
                self._file_index_root = root
                self._file_search_index = index
                self._file_index = index.labels
            else:
                self._start_file_index_build(root)
                project_candidates = find_file_completions(
                    root,
                    query,
                    (),
                    limit=project_limit,
                    include_hidden=search.include_hidden,
                    fzf_options=search.fzf_options,
                    use_global_fzf_options=search.use_global_fzf_options,
                    priority_directories=search.priority_directories,
                )
                if project_candidates:
                    self._show_file_completions(project_candidates)
                else:
                    self._hide_completions()
                return

        if self._file_search_index is not None and self._file_search_index.root == root:
            project_candidates = self._file_search_index.search(
                query,
                limit=project_limit,
                include_hidden=search.include_hidden,
                fzf_options=search.fzf_options,
                use_global_fzf_options=search.use_global_fzf_options,
            )
        else:
            project_candidates = find_file_completions(
                root,
                query,
                self._file_index,
                limit=project_limit,
                include_hidden=search.include_hidden,
                fzf_options=search.fzf_options,
                use_global_fzf_options=search.use_global_fzf_options,
                priority_directories=search.priority_directories,
            )

        if project_candidates:
            self._show_file_completions(project_candidates)
        else:
            self._hide_completions()

        if not search_system:
            return
        cache_key = (root, query)
        if cache_key in self._system_completion_cache:
            self._merge_system_file_completions(
                query,
                root,
                project_candidates,
                self._system_completion_cache[cache_key],
            )
            return

        self._system_completion_timer = self.set_timer(
            SYSTEM_COMPLETION_DEBOUNCE,
            lambda: self._start_system_file_search(
                query,
                root,
                project_candidates,
                search,
            ),
        )

    def _start_system_file_search(
        self,
        query: str,
        root: Path,
        project_candidates: list[FileCompletion],
        search: FileSearchConfig,
    ) -> None:
        self._system_completion_timer = None

        def search_outside_project() -> None:
            worker = get_current_worker()
            candidates = find_system_file_completions(
                root,
                query,
                include_hidden=search.include_hidden,
                skipped_directories=search.skipped_directories,
                exclude_patterns=search.exclude_patterns,
                exclude_paths=search.exclude_paths,
                system_search_roots=search.system_search_roots,
                fzf_options=search.fzf_options,
                use_global_fzf_options=search.use_global_fzf_options,
                cancelled=lambda: worker.is_cancelled,
            )
            if worker.is_cancelled:
                return
            try:
                self.call_from_thread(
                    self._merge_system_file_completions,
                    query,
                    root,
                    project_candidates,
                    candidates,
                )
            except RuntimeError:
                pass

        self.run_worker(
            search_outside_project,
            thread=True,
            exclusive=True,
            group=SYSTEM_COMPLETION_WORKER_GROUP,
            exit_on_error=False,
        )

    def _show_file_completions(self, candidates: list[FileCompletion]) -> None:
        if not candidates:
            self._hide_completions()
            return
        self._completion_candidates = candidates
        self._completion_kind = "file"
        options = self.query_one("#prompt-completions", OptionList)
        options.clear_options()
        options.add_options(
            Option(candidate.label, id=str(index)) for index, candidate in enumerate(candidates)
        )
        options.styles.height = 8
        options.highlighted = 0
        options.display = True

    def _merge_system_file_completions(
        self,
        query: str,
        root: Path,
        project_candidates: list[FileCompletion],
        system_candidates: list[FileCompletion],
    ) -> None:
        cache_key = (root, query)
        if (
            cache_key not in self._system_completion_cache
            and len(self._system_completion_cache) >= MAX_SYSTEM_COMPLETION_CACHE
        ):
            self._system_completion_cache.pop(next(iter(self._system_completion_cache)))
        self._system_completion_cache[cache_key] = system_candidates
        context = self._completion_context("file")
        if context is None or context.query != query or self._search_root() != root:
            return
        project_paths = {candidate.path for candidate in project_candidates}
        combined = project_candidates + [
            candidate for candidate in system_candidates if candidate.path not in project_paths
        ]
        self._show_file_completions(combined[:12])

    def _show_named_completions(
        self,
        kind: Literal["slash", "skill", "template"],
        candidates: Sequence[NamedCompletion],
        token_prefix: str,
        *,
        token_suffix: str = "",
    ) -> None:
        if not candidates:
            self._hide_completions()
            return
        self._completion_candidates = list(candidates)
        self._completion_kind = kind
        options = self.query_one("#prompt-completions", OptionList)
        options.clear_options()
        rendered: list[Option] = []
        for index, candidate in enumerate(candidates):
            prompt = Text(no_wrap=True, overflow="ellipsis")
            prompt.append(
                f"{token_prefix}{candidate.name}{token_suffix}",
                style=Style(bold=True),
            )
            description = " ".join(candidate.description.split())
            if description:
                prompt.append("\n")
                prompt.append(description, style=Style(dim=True))
            rendered.append(Option(prompt, id=str(index)))
        options.add_options(rendered)
        options.styles.height = 8
        options.highlighted = 0
        options.display = True

    def _update_slash_completions(self) -> None:
        context = self._completion_context("slash")
        candidates = (
            filter_named_completions(
                context.query,
                SLASH_COMPLETIONS,
                allow_infix=False,
            )
            if context is not None
            else []
        )
        self._show_named_completions("slash", candidates, "/", token_suffix=":")

    def _all_skills(self) -> tuple[Skill, ...]:
        if self._skill_catalog is None:
            local = discover_local_skills(
                self._project_root(),
                global_dirs=self.config.skill_directories,
            )
            by_name = {skill.name: skill for skill in local}
            target = self._selected_target()
            if target:
                for skill in target.skills:
                    by_name.setdefault(skill.name, skill)
            self._skill_catalog = tuple(by_name.values())
        return self._skill_catalog

    def _available_skills(self) -> Sequence[Skill]:
        return [skill for skill in self._all_skills() if skill.user_invocable]

    def _update_skill_completions(self) -> None:
        context = self._completion_context("skill")
        candidates = (
            filter_named_completions(context.query, self._available_skills())
            if context is not None
            else []
        )
        self._show_named_completions("skill", candidates, "/skill:")

    def _update_template_completions(self) -> None:
        context = self._completion_context("template")
        candidates = (
            filter_named_completions(context.query, self.prompt_templates)
            if context is not None
            else []
        )
        self._show_named_completions("template", candidates, "/prompt:")

    def _hide_completions(self) -> None:
        self._completion_candidates = []
        self._completion_kind = None
        self.query_one("#prompt-completions", OptionList).display = False

    def _handle_completion_key(self, key: str) -> bool:
        options = self.query_one("#prompt-completions", OptionList)
        if not options.display or not self._completion_candidates:
            return False
        if key == "tab":
            self._accept_completion(options.highlighted or 0)
        elif key == "down":
            current = options.highlighted or 0
            options.highlighted = (current + 1) % len(self._completion_candidates)
        elif key == "up":
            current = options.highlighted or 0
            options.highlighted = (current - 1) % len(self._completion_candidates)
        elif key == "escape":
            self._hide_completions()
        else:
            return False
        return True

    def _accept_completion(self, index: int) -> None:
        if self._completion_kind == "file":
            self._accept_file_completion(index)
        elif self._completion_kind == "skill":
            self._accept_skill_completion(index)
        elif self._completion_kind == "template":
            self._accept_template_completion(index)
        elif self._completion_kind == "slash":
            self._accept_slash_completion(index)

    def _accept_slash_completion(self, index: int) -> None:
        if index < 0 or index >= len(self._completion_candidates):
            return
        candidate = self._completion_candidates[index]
        context = self._completion_context("slash")
        if context is None or not isinstance(candidate, SlashCompletion):
            self._hide_completions()
            return
        start, end = context.start, context.end
        editor = self.query_one("#prompt-editor", TextArea)
        result = editor.replace(
            candidate.token,
            start,
            end,
            maintain_selection_offset=False,
        )
        editor.move_cursor(result.end_location)
        self._update_completions()
        editor.focus()

    def _accept_file_completion(self, index: int) -> None:
        if index < 0 or index >= len(self._completion_candidates):
            return
        candidate = self._completion_candidates[index]
        context = self._completion_context("file")
        if context is None or not isinstance(candidate, FileCompletion):
            self._hide_completions()
            return
        start, end = context.start, context.end
        editor = self.query_one("#prompt-editor", TextArea)
        result = editor.replace("", start, end, maintain_selection_offset=False)
        editor.move_cursor(result.end_location)
        self._hide_completions()
        try:
            self._add_attachment(candidate.path)
        except (OSError, ValueError) as error:
            self.notify(str(error), severity="error")
        editor.focus()

    def _accept_skill_completion(self, index: int) -> None:
        if index < 0 or index >= len(self._completion_candidates):
            return
        candidate = self._completion_candidates[index]
        context = self._completion_context("skill")
        if context is None or not isinstance(candidate, Skill):
            self._hide_completions()
            return
        start, end = context.start, context.end
        editor = self.query_one("#prompt-editor", TextArea)
        row, column = end
        line = editor.document.get_line(row)
        suffix = "" if column < len(line) and line[column].isspace() else " "
        result = editor.replace(
            f"{candidate.token}{suffix}",
            start,
            end,
            maintain_selection_offset=False,
        )
        editor.move_cursor(result.end_location)
        self._hide_completions()
        editor.focus()

    def _accept_template_completion(self, index: int) -> None:
        if index < 0 or index >= len(self._completion_candidates):
            return
        candidate = self._completion_candidates[index]
        context = self._completion_context("template")
        if context is None or not isinstance(candidate, PromptTemplate):
            self._hide_completions()
            return
        start, end = context.start, context.end
        editor = self.query_one("#prompt-editor", TextArea)
        row, column = end
        line = editor.document.get_line(row)
        suffix = "" if column < len(line) and line[column].isspace() else " "
        result = editor.replace(
            f"{candidate.reference}{suffix}",
            start,
            end,
            maintain_selection_offset=False,
        )
        editor.move_cursor(result.end_location)
        self._hide_completions()
        editor.focus()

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
        expanded, missing = expand_prompt_references(
            editor.text,
            self.prompt_templates,
        )
        if missing:
            self.notify(
                f"Missing Prompt template: {', '.join(missing)}",
                severity="error",
            )
            return
        if expanded == editor.text:
            self.notify(
                "Add a Prompt template with /prompt: before expanding",
                severity="warning",
            )
            return
        editor.load_text(expanded)
        editor.focus()
        self._capture_text()
        self._persist_draft()

    def _apply_split(self, viewport: Size) -> None:
        workspace = self.query_one("#workspace", Horizontal)
        editor = self.query_one(PromptPane)
        stacked = uses_stacked_layout(viewport)
        if stacked != self._stacked:
            self._stacked = stacked
            self.default_screen.set_class(stacked, "stacked")
        if stacked:
            editor.styles.width = "1fr"
            editor.styles.height = f"{self._vertical_split * 100:.1f}%"
            return

        # Resize events report the new viewport before the workspace is laid out.
        available_width = viewport.width - workspace.styles.gutter.width
        desired_width = round(available_width * self._horizontal_split)
        maximum_width = available_width - MIN_SIDE_PANE_WIDTH - WIDTH_HANDLE_SIZE
        editor.styles.width = min(desired_width, maximum_width)
        editor.styles.height = "1fr"

    def _selected_target(self) -> Target | None:
        if self.selected_target_id is None:
            return None
        return self.targets.get(self.selected_target_id)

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
        target = self._selected_target()
        if target is not None:
            return target.serialize(draft)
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

    async def _inject(self) -> None:
        if self.edit_path is not None:
            try:
                serialized = self._serialize_current_draft()
                target = self._selected_target()
                if target is not None:
                    await target.inject(
                        text=serialized,
                        draft_id=self.draft.id,
                        revision=self.draft.revision,
                    )
                else:
                    self._write_edit_file(serialized)
            except (OSError, ValueError) as error:
                self.notify(str(error), severity="error")
                return
            self.exit()
            return

        target = self._selected_target()
        if target is None:
            self.notify(
                "No active target is available. Use Copy (F5) or start a supported tool.",
                severity="warning",
            )
            return

        self._capture_text()
        try:
            serialized = target.serialize(self.draft)
        except (OSError, ValueError) as error:
            self.notify(str(error), severity="error")
            return
        if not serialized.strip():
            self.notify("The draft is empty", severity="warning")
            return

        self.draft.revision += 1
        self._persist_draft()
        self._set_status(f"Injecting revision {self.draft.revision}…")
        try:
            response = await target.inject(
                text=serialized,
                draft_id=self.draft.id,
                revision=self.draft.revision,
            )
        except (ConnectionError, OSError, TimeoutError, ValueError) as error:
            self._set_status("Injection failed")
            self.notify(str(error), severity="error")
            self.action_refresh_targets()
            return

        digest = str(response.get("sha256", ""))[:8]
        suffix = f" · {digest}" if digest else ""
        self._set_status(f"Injected revision {self.draft.revision}{suffix}")
        self.notify(f"{target.integration_name}'s input was replaced. Review and submit it there.")

    def action_inject(self) -> None:
        self.run_worker(self._inject(), exclusive=True, group="inject")

    def action_prompts(self) -> None:
        self.run_worker(
            self._choose_prompt_template(),
            exclusive=True,
            group="prompt-templates",
        )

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
        editor = self.query_one(PromptTextArea)
        try:
            start, end = editor.rewrite_range(self.draft.attachments)
        except ValueError as error:
            self.notify(str(error), severity="warning")
            return
        scope = self._editing_scope()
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

        button = self.query_one("#rewrite", Button)
        button.disabled = True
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
                        elapsed = now - started
                        self._set_status(f"{prefix} ({elapsed:.1f}s · {total_chars} chars)")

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
                    if editor.text != original:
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
                    self.notify("Rewrite applied. Nothing was sent to the target.")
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
            button.disabled = False
            self._set_status("")

    def action_choose_file(self) -> None:
        self._open_file_picker()

    def action_refresh_targets(self) -> None:
        self._cancel_system_completion_search()
        self.prompt_templates = load_prompt_templates(self.config.prompt_templates.directory)
        self._invalidate_file_index()
        self._skill_catalog = None
        target_select = self.query_one("#target", Select)
        previous = self.selected_target_id
        self.targets = {}
        for provider in self.target_providers:
            try:
                found = provider.discover_targets()
                self.targets.update((target.selection_id, target) for target in found)
            except (OSError, ValueError) as error:
                self.notify(f"Target discovery failed: {error}", severity="warning")
        options = (
            [(target.summary, selection_id) for selection_id, target in self.targets.items()]
            if self.targets
            else [(self.NO_TARGET_LABEL, self.NO_TARGET_ID)]
        )
        target_select.set_options(options)
        if self.targets:
            self.selected_target_id = (
                previous if previous in self.targets else next(iter(self.targets))
            )
            target_select.disabled = False
            target_select.value = self.selected_target_id
        else:
            target_select.value = self.NO_TARGET_ID
            target_select.disabled = True
            self.selected_target_id = None
        if previous != self.selected_target_id:
            self._folder_override = None
        self._display_folder()
        self._refresh_attachment_markers()
        if not self.is_headless:
            self._start_file_index_build(self._search_root())
        self._update_completions()

    @on(TextArea.SelectionChanged, "#prompt-editor")
    def selection_changed(self, event: TextArea.SelectionChanged) -> None:
        selected = not event.selection.is_empty
        actions = self.query_one("#actions")
        if actions.has_class("selecting") != selected:
            if selected:
                self._cancel_system_completion_search()
                self._hide_completions()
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
        editor.focus()

    @on(DragHandle.Dragged)
    def divider_dragged(self, event: DragHandle.Dragged) -> None:
        workspace = self.query_one("#workspace", Horizontal)
        if event.handle.id == "height-handle":
            editor = self.query_one(PromptPane)
            available = max(1, editor.size.height)
            position = event.screen_y - editor.region.y - 1
            editor.prompt_split = min(0.97, max(0.25, position / available))
            editor.resize_prompt(available)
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
        if self.draft.attachments:
            lines = event.text_area.document.lines
            if not self._reconcile_attachments_lines(lines):
                self._sync_attachment_counts(lines)
        self._update_completions()

    @on(OptionList.OptionSelected, "#prompt-completions")
    def completion_selected(self, event: OptionList.OptionSelected) -> None:
        self._accept_completion(event.option_index)

    @on(Select.Changed, "#target")
    def target_changed(self, event: Select.Changed) -> None:
        if event.value == self.NO_TARGET_ID and self.targets:
            return
        target_id = None if event.value is Select.NULL else str(event.value)
        target_id = target_id if target_id in self.targets else None
        if target_id == self.selected_target_id:
            return
        self.selected_target_id = target_id
        self._skill_catalog = None
        self._refresh_attachment_markers()
        self._set_folder(None)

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
        match event.button.id:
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
            case "inject":
                self.action_inject()
            case "copy":
                self.action_copy_prompt()
            case "rewrite":
                self.action_rewrite()
            case "delete":
                self._delete_selection()
            case "refresh-targets":
                self.action_refresh_targets()
            case "insert-attachment":
                self._insert_selected_attachment()
            case "replace-attachment":
                self._open_file_picker(replace=True)
            case "remove-attachment":
                self._remove_selected_attachment()

    def _get_or_mount_image_preview(self) -> Any:
        if self._image_preview is None:
            # Lazily import textual_image so startup avoids Pillow and terminal escape probes.
            from textual_image.widget import Image

            image = Image(None, id="image-preview")
            image.display = False
            self.query_one("#side-pane", VerticalScroll).mount(image)
            self._image_preview = image
        return self._image_preview

    def _show_attachment_preview(self, attachment: Attachment | None) -> None:
        text_preview = self.query_one("#text-preview", TextArea)
        path = self.query_one("#preview-path", Static)
        message = self.query_one("#preview-message", Static)
        if self._image_preview is not None:
            self._image_preview.image = None
            self._image_preview.display = False
        if text_preview.display:
            text_preview.clear()
            text_preview.display = False

        if attachment is None:
            path.display = False
            message.display = True
            message.update("Select an attachment")
            return

        path.display = True
        path.update(attachment.display_path)
        if attachment.source.is_dir():
            message.display = True
            message.update("Directory preview unavailable")
            return
        if attachment.kind == "image" and attachment.source.exists():
            image = self._get_or_mount_image_preview()
            image.image = attachment.source
            image.display = True
            message.display = False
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

    def _sync_attachment_counts(self, lines: Sequence[str]) -> None:
        """Update table reference counts without joining full text unless a count changed."""
        ordered = sorted(
            self.draft.attachments,
            key=lambda item: len(item.editor_token),
            reverse=True,
        )
        new_counts = {attachment.id: 0 for attachment in ordered}
        for line in lines:
            if "@" not in line:
                continue
            remaining = line
            for attachment in ordered:
                token = attachment.editor_token
                if token in remaining:
                    occurrences = remaining.count(token)
                    new_counts[attachment.id] += occurrences
                    remaining = remaining.replace(token, f"\0{attachment.id}\0")
        if new_counts != self._attachment_counts:
            self._attachment_counts = new_counts
            table = self.query_one("#attachments", DataTable)
            table.clear()
            for attachment in self.draft.attachments:
                table.add_row(
                    attachment.display_path,
                    f"×{new_counts.get(attachment.id, 0)}",
                    key=attachment.id,
                )

    def _reconcile_attachments_lines(self, lines: Sequence[str]) -> list[Attachment]:
        present: set[str] = set()
        pending = list(self.draft.attachments)
        for line in lines:
            if not pending or "@" not in line:
                continue
            still_pending: list[Attachment] = []
            for item in pending:
                if item.editor_token in line:
                    present.add(item.id)
                else:
                    still_pending.append(item)
            pending = still_pending
        if not pending:
            return []
        removed = pending
        removed_ids = {item.id for item in removed}
        self.draft.attachments = [
            item for item in self.draft.attachments if item.id not in removed_ids
        ]
        if self.selected_attachment_id in removed_ids:
            self.selected_attachment_id = None
            self._reset_attachment_preview()
        self._sync_attachment_counts(lines)
        return removed

    def _reconcile_attachments(self, text: str) -> list[Attachment]:
        removed = [item for item in self.draft.attachments if item.editor_token not in text]
        if not removed:
            return []
        removed_ids = {item.id for item in removed}
        self.draft.attachments = [
            item for item in self.draft.attachments if item.id not in removed_ids
        ]
        if self.selected_attachment_id in removed_ids:
            self.selected_attachment_id = None
            self._reset_attachment_preview()
        self._refresh_attachment_table(text)
        return removed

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

        self.draft.attachments = [
            item for item in self.draft.attachments if item.id != self.selected_attachment_id
        ]
        editor = self.query_one("#prompt-editor", TextArea)
        text = _remove_token_occurrences(editor.text, removed.editor_token)
        self.draft.text = text
        editor.load_text(text)
        self.selected_attachment_id = None
        self._refresh_attachment_table(text)
        self._reset_attachment_preview()
        self._persist_draft()
        editor.focus()
