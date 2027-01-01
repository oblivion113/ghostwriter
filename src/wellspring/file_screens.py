from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import HorizontalScroll
from textual.widgets import Button, DirectoryTree, Input, Static
from textual.widgets.tree import TreeNode

from .settings_screens import SettingsPopup
from .themes import get_palette


class FolderInput(Input):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("tab", "complete_folder", "Complete folder"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def action_cancel(self) -> None:
        self.screen.query_one("#prompt-editor").focus()

    def __init__(self, path: Path) -> None:
        super().__init__(str(path), id="folder-path", compact=True, select_on_focus=True)
        self.base = path
        self._matches: list[str] = []
        self._index = 0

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


@dataclass(frozen=True, slots=True)
class FileChoice:
    folder: Path | None = None
    paths: tuple[Path, ...] = ()


class FileTree(DirectoryTree):
    ICON_NODE = "▸ "
    ICON_NODE_EXPANDED = "▾ "
    ICON_FILE = "  "
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("right,l", "descend", "Expand / enter"),
        Binding("left,h", "ascend", "Collapse / parent"),
        Binding("j", "cursor_down", "Next"),
        Binding("k", "cursor_up", "Previous"),
        Binding("space", "mark", "Mark"),
    ]

    def __init__(self, folder: Path, multiple: bool) -> None:
        self.marked: dict[Path, None] = {}
        self.multiple = multiple
        super().__init__(folder, id="file-tree")

    def render_label(self, node: TreeNode, base_style: Style, style: Style) -> Text:
        label = super().render_label(node, base_style, style)
        if self.multiple and node.data is not None:
            palette = get_palette(self.app.theme)
            checked = node.data.path in self.marked
            mark = Text(
                "[✓] " if checked else "[ ] ",
                style=Style(bold=True, color=palette.success) if checked else Style(color=palette.muted),
            )
            mark.apply_meta({"mark": True})
            return mark + label
        return label

    def on_click(self, event: events.Click) -> None:
        meta = event.style.meta
        if meta.get("mark") and "line" in meta:
            event.stop()
            event.prevent_default()
            self.cursor_line = meta["line"]
            self.action_mark()

    def action_descend(self) -> None:
        node = self.cursor_node
        if node and node.allow_expand:
            if not node.is_expanded:
                node.expand()
            elif node.children:
                self.move_cursor(node.children[0])

    def action_ascend(self) -> None:
        node = self.cursor_node
        if node and node.is_expanded:
            node.collapse()
        elif node and node.parent:
            self.move_cursor(node.parent)
        else:
            self.path = self.path.parent

    def action_mark(self) -> None:
        node = self.cursor_node
        if not self.multiple or node is None or node.data is None:
            return
        path = node.data.path
        if path in self.marked:
            del self.marked[path]
        else:
            self.marked[path] = None
        node.set_label(node.label)
        count = len(self.marked)
        self.screen.query_one("#tree-insert", Button).label = (
            f"Insert ({count})" if count else "Insert"
        )


class FileTreeScreen(SettingsPopup[FileChoice | None]):
    AUTO_FOCUS = "#file-tree"
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("backspace", "parent", "Parent"),
        Binding("ctrl+enter", "insert", "Insert", priority=True),
        Binding("ctrl+g", "use_folder", "Use folder"),
    ]

    def __init__(self, folder: Path, *, replace: bool = False) -> None:
        super().__init__("Replace attachment" if replace else "Files", back=False)
        self.replace = replace
        self.browser = FileTree(folder, multiple=not replace)

    def compose_body(self) -> ComposeResult:
        yield self.browser
        hint = "← →  Collapse / expand    Backspace  Parent    Ctrl+Enter  Confirm"
        if not self.replace:
            hint += "    Space  Mark    Ctrl+G  Use folder"
        yield Static(hint, classes="tree-hint")
        with HorizontalScroll(classes="dialog-actions", can_focus=False):
            yield Button(
                "Replace" if self.replace else "Insert",
                id="tree-insert",
                classes="tool-button primary-action",
                compact=True,
                flat=True,
            )
            if not self.replace:
                yield Button(
                    "Use folder", id="tree-folder", classes="ghost-button", compact=True, flat=True
                )
            yield Button("Parent", id="tree-parent", classes="ghost-button", compact=True, flat=True)

    @on(Button.Pressed, "#tree-parent")
    def action_parent(self) -> None:
        self.browser.path = self.browser.path.parent
        self.browser.focus()

    @on(DirectoryTree.FileSelected)
    def select_file(self, event: DirectoryTree.FileSelected) -> None:
        if self.replace:
            self.dismiss(FileChoice(paths=(event.path,)))
        else:
            self.browser.move_cursor(event.node)
            self.browser.action_mark()

    @on(Button.Pressed, "#tree-folder")
    def action_use_folder(self) -> None:
        node = self.browser.cursor_node
        if self.replace or not node or not node.data:
            return
        if not node.allow_expand:
            self.notify("Highlight a folder first", severity="warning")
            return
        self.dismiss(FileChoice(folder=node.data.path))

    @on(Button.Pressed, "#tree-insert")
    def action_insert(self) -> None:
        node = self.browser.cursor_node
        if self.browser.marked:
            self.dismiss(FileChoice(paths=tuple(self.browser.marked)))
        elif node and node.data:
            self.dismiss(FileChoice(paths=(node.data.path,)))
