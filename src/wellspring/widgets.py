from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar, Literal

from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.document._document_navigator import DocumentNavigator
from textual.events import Resize
from textual.geometry import Size
from textual.message import Message
from textual.widgets import Button, Input, Static, TextArea
from textual.widgets.text_area import Selection

from .delivery import copy_to_system_clipboard
from .draft_tabs import DraftTabs
from .library import PROMPT_REFERENCE_PATTERN
from .model import Attachment
from .themes import ThemePalette, build_text_area_theme, get_palette
from .wrapping import NaturalWrappedDocument

SKILL_TOKEN_PATTERN = re.compile(r"(?<!\S)/skill:[a-z0-9-]+(?=$|\s)")
MIN_TABS_WIDTH = 16
MAX_TABS_WIDTH = 42
MIN_WRITING_WIDTH = 30

_ANTIGRAVITY = (
    "...01...",
    "..5412..",
    "..67EF..",
    ".68..DF.",
    ".9B..CD.",
    "AA....CC",
)
_WAVE = (
    "....333..",
    "...32223.",
    "..321.32.",
    ".321..3..",
    "32101..33",
    "11001222.",
)


def _pixels(rows: tuple[str, ...], colors: tuple[str, ...]) -> Text:
    """Each terminal cell holds two square pixels. Dots leave the background untouched."""
    mark = Text()
    for y in range(0, len(rows), 2):
        if y:
            mark.append("\n")
        for top, bottom in zip(rows[y], rows[y + 1], strict=True):
            if top == bottom == ".":
                mark.append(" ")
            elif top == bottom:
                mark.append("█", style=colors[int(top, 16)])
            elif top == ".":
                mark.append("▄", style=colors[int(bottom, 16)])
            else:
                background = None if bottom == "." else colors[int(bottom, 16)]
                mark.append("▀", style=Style(color=colors[int(top, 16)], bgcolor=background))
    return mark


def uses_stacked_layout(size: Size) -> bool:
    """Require a landscape pane, accounting for cells taller than they are wide."""
    return size.width < 95 or size.width * 5 < size.height * 11


class SessionBanner(Horizontal):
    def __init__(self, caller: str | None) -> None:
        super().__init__(id="session-banner")
        self.caller = caller

    def _key_hints(self, available: int) -> str:
        delivery = "Ctrl+Enter Return · Ctrl+Q Cancel" if self.caller else "F5 Copy · Ctrl+Q Quit"
        for tabs in ("Ctrl+N New draft · Ctrl+T Tab options", "Ctrl+N New · Ctrl+T Tabs"):
            hints = f"{tabs} · {delivery}"
            if len(hints) <= available:
                return hints
        return delivery

    def compose(self) -> ComposeResult:
        name = {"Pi": "Pi CLI", "Antigravity": "Antigravity CLI"}.get(
            self.caller, self.caller or "Wellspring"
        )
        mode = (
            "Temporary tabs · Returns this draft only"
            if self.caller
            else "Standalone · Drafts saved locally"
        )
        yield Static(id="session-mark")
        with Vertical(id="session-details"):
            yield Static(name, id="session-name", markup=False)
            yield Static(mode, id="session-mode")
        yield Static(id="session-keys")

    def on_resize(self) -> None:
        self.apply_palette(get_palette(self.app.theme))

    def apply_palette(self, palette: ThemePalette) -> None:
        if self.caller == "Antigravity":
            mark = _pixels(_ANTIGRAVITY, palette.antigravity)
        elif self.caller == "Claude Code":
            mark = Text(" █▜███▜▌ \n▀██████▛▘\n ▘▘   ▘▘ ", style=palette.claude)
        elif self.caller is None:
            mark = _pixels(_WAVE, (*palette.wave, palette.ink))
        elif self.caller == "Pi":
            # Pi's four-cell terminal mark, using the current palette.
            mark = Text()
            mark.append("▀", style=Style(color=palette.error, bgcolor=palette.secondary))
            mark.append("▀█ \n", style=palette.error)
            mark.append("█▀ ", style=palette.secondary)
            mark.append("█", style=palette.primary)
        else:
            mark = Text("╭──╮\n╰›─╯", style=palette.primary)
        self.query_one("#session-mark", Static).update(mark)
        details_width = 40 if self.caller else 34
        available = self.size.width - max(map(len, mark.plain.splitlines())) - details_width - 4
        self.query_one("#session-keys", Static).update(self._key_hints(available))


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
        horizontal = self.id == "attachments-handle" or (
            self.id == "width-handle" and self.screen.has_class("stacked")
        )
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
    """Adjust responsive prompt chrome against the pane Textual actually laid out."""

    def __init__(self) -> None:
        super().__init__(id="editor-pane")
        self.tabs_width: int | None = None

    def on_resize(self, event: Resize) -> None:
        self.resize_prompt(event.size.height)

    def resize_prompt(self, height: int) -> None:
        self.set_class(height < 18, "short")
        roomy = not self.screen.has_class("stacked") and self.size.width >= 76 and height >= 18
        self.set_class(roomy, "roomy")
        self.sync_tabs_width(roomy)

    def sync_tabs_width(self, roomy: bool) -> None:
        tabs = self.query_one("#draft-tabs", DraftTabs)
        if not roomy or self.tabs_width is None:
            tabs.styles.width = None
            return
        region_width = self.query_one("#prompt-region").size.width or self.size.width
        max_width = max(MIN_TABS_WIDTH, min(MAX_TABS_WIDTH, region_width - MIN_WRITING_WIDTH))
        tabs.styles.width = max(MIN_TABS_WIDTH, min(max_width, self.tabs_width))


class WritingArea(Vertical):
    def on_resize(self, event: Resize) -> None:
        width = event.size.width
        self.set_class(width < 74, "narrow")
        self.set_class(width < 64, "tight")
        self.set_class(width < 48 and event.size.height >= 5, "wrap-actions")
        self.query_one("#prompts", Button).label = "Skills" if width < 64 else "Skills & Prompts"


class FolderInput(Input):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("tab", "complete_folder", "Complete folder"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, path: Path) -> None:
        super().__init__(str(path), id="folder-path", compact=True, select_on_focus=True)
        self.base = path
        self._matches: list[str] = []
        self._index = 0

    def action_cancel(self) -> None:
        self.screen.query_one("#prompt-editor").focus()

    def resolve_folder(self) -> Path:
        if not self.value:
            raise ValueError("Enter a folder path")
        folder = (self.base / Path(self.value).expanduser()).resolve(strict=True)
        if not folder.is_dir():
            raise ValueError(f"Not a folder: {folder}")
        return folder

    def action_complete_folder(self) -> None:
        if self._matches and self._matches[self._index] == self.value:
            self._index = (self._index + 1) % len(self._matches)
        else:
            try:
                value = str(Path.home()) + os.sep if self.value == "~" else self.value
                parent, prefix = os.path.split(value)
                directory = self.base / Path(parent).expanduser()
                with os.scandir(directory) as entries:
                    self._matches = sorted(
                        os.path.join(parent, item.name, "")
                        for item in entries
                        if item.name.casefold().startswith(prefix.casefold()) and item.is_dir()
                    )
            except (OSError, RuntimeError, ValueError) as error:
                self.notify(str(error), severity="warning")
                return
            if not self._matches:
                self.notify("No matching folders", severity="warning")
                return
            self._index = 0
        self.value = self._matches[self._index]
        self.action_end()
        if len(self._matches) == 1:
            self._matches.clear()


class PromptTextArea(TextArea):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+a,super+a", "select_all", "Select all"),
        Binding("f9", "select_paragraph", "Select paragraph"),
    ]
    COMPONENT_CLASSES = TextArea.COMPONENT_CLASSES | {
        "prompt-attachment",
        "prompt-skill",
        "prompt-template",
    }

    def __init__(
        self,
        *args: object,
        tab_behavior: Literal["focus", "indent"] = "indent",
        **kwargs: object,
    ) -> None:
        super().__init__(*args, tab_behavior=tab_behavior, **kwargs)
        self.indent_width = 2
        self._style_cache_theme: str | None = None
        self._attachment_style: Style | None = None
        self._skill_style: Style | None = None
        self._template_style: Style | None = None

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

    def apply_palette(self, palette: ThemePalette) -> None:
        theme = build_text_area_theme(palette, workspace=True)
        self.register_theme(theme)
        self.theme = theme.name
        self._style_cache_theme = None
        self._attachment_style = None
        self._skill_style = None
        self._template_style = None
        self.refresh()

    def _set_document(self, text: str, language: str | None) -> None:
        super()._set_document(text, language)
        self.wrapped_document = NaturalWrappedDocument(
            self.document,
            tab_width=self.indent_width,
        )
        self.navigator = DocumentNavigator(self.wrapped_document)
        self._rewrap_and_refresh_virtual_size()

    def _token_styles(self) -> tuple[Style, Style, Style]:
        theme_name = self.app.theme
        if self._style_cache_theme != theme_name or self._attachment_style is None:
            self._attachment_style = self.get_component_rich_style("prompt-attachment")
            self._skill_style = self.get_component_rich_style("prompt-skill")
            self._template_style = self.get_component_rich_style("prompt-template")
            self._style_cache_theme = theme_name
        return self._attachment_style, self._skill_style, self._template_style  # type: ignore[return-value]

    def get_line(self, line_index: int) -> Text:
        line = super().get_line(line_index)
        plain = line.plain
        if "@" not in plain and "/" not in plain:
            return line
        draft = getattr(self.app, "draft", None)
        if draft is None:
            return line
        attachment_style, skill_style, template_style = self._token_styles()
        if "@" in plain and draft.attachments:
            for attachment in draft.attachments:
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
        handler = getattr(self.app, "_handle_completion_key", None)
        if callable(handler) and handler(event.key):
            event.stop()
            event.prevent_default()
