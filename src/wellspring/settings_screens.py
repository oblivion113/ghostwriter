from __future__ import annotations

from collections.abc import Iterable
from inspect import isawaitable
from typing import ClassVar

from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Resize
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from .layout import uses_stacked_layout
from .themes import get_palette


class SettingsPopup[Result](ModalScreen[Result]):
    """Keep navigation visible while the settings page scrolls."""

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "dismiss_page", show=False)]

    def __init__(self, title: str, *, back: bool = True, classes: str | None = None) -> None:
        super().__init__(classes=classes)
        self.dialog_title = title
        self.back = back

    def on_resize(self, event: Resize) -> None:
        self.set_class(uses_stacked_layout(event.size), "settings-compact")

    def compose(self) -> ComposeResult:
        with Vertical(classes="settings-dialog"):
            with Horizontal(classes="settings-dialog-header"):
                title = f"Settings / {self.dialog_title}" if self.back else self.dialog_title
                yield Label(title, classes="settings-dialog-title")
                yield Button(
                    "Back" if self.back else "Close",
                    id="settings-back" if self.back else "settings-close",
                    classes="ghost-button settings-dismiss",
                    compact=True,
                    flat=True,
                    tooltip="Return to Settings (Esc)" if self.back else "Close (Esc)",
                )
            yield from self.compose_body()

    def compose_body(self) -> ComposeResult:
        yield from ()

    @on(Button.Pressed, ".settings-dismiss")
    def action_dismiss_page(self) -> None:
        self.dismiss()


class SettingsMenu(SettingsPopup[None]):
    AUTO_FOCUS = "#settings-search"
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("up", "navigate('cursor_up')", show=False),
        Binding("down", "navigate('cursor_down')", show=False),
        Binding("pageup", "navigate('page_up')", show=False),
        Binding("pagedown", "navigate('page_down')", show=False),
    ]

    def __init__(
        self, title: str, commands: Iterable[SystemCommand], *, back: bool = False
    ) -> None:
        super().__init__(title, back=back, classes="settings-menu-popup")
        self.commands = tuple(commands)

    def _options(self, query: str = "") -> Iterable[Option | None]:
        terms = query.casefold().split()
        for index, command in enumerate(self.commands):
            if terms:
                searchable = f"{command.title} {command.help}".casefold()
                if not all(term in searchable for term in terms):
                    continue
            label = Text().append(command.title, style="bold")
            if command.help:
                label.append(f"\n{command.help}", style="dim")
            yield Option(label, id=str(index))
            yield None

    def compose_body(self) -> ComposeResult:
        yield Input(placeholder="Type to filter…", id="settings-search", compact=True)
        yield OptionList(*self._options(), id="settings-choices", compact=True, markup=False)

    def on_mount(self) -> None:
        self.query_one(OptionList).action_first()

    @on(Input.Changed, "#settings-search")
    def filter_options(self, event: Input.Changed) -> None:
        options = list(self._options(event.value))
        choices = self.query_one(OptionList)
        choices.set_options(options or (Option("No matching options", disabled=True),))
        choices.highlighted = 0 if options else None

    @on(Input.Submitted, "#settings-search")
    def select_from_search(self) -> None:
        self.query_one(OptionList).action_select()

    async def action_navigate(self, action: str) -> None:
        await self.app.run_action(action, self.query_one(OptionList))

    @on(OptionList.OptionSelected, "#settings-choices")
    async def select_option(self, event: OptionList.OptionSelected) -> None:
        if event.option_id is None or not self.is_current:
            return
        result = self.commands[int(event.option_id)].callback()
        if isawaitable(result):
            await result
        if self.back:
            self.dismiss()


class KeymapScreen(SettingsPopup[None]):
    AUTO_FOCUS = "#keymap-scroll"

    def __init__(self, source: Screen) -> None:
        super().__init__("Help · Keyboard shortcuts", back=False)
        self.bindings_snapshot = tuple(source.active_bindings.values())

    def compose_body(self) -> ComposeResult:
        palette = get_palette(self.app.theme)
        grouped: dict[tuple[object, str, str], list[str]] = {}
        for namespace, binding, enabled, _ in self.bindings_snapshot:
            if enabled and binding.description and not binding.system:
                keys = grouped.setdefault((namespace, binding.action, binding.description), [])
                keys.append(self.app.get_key_display(binding))

        table = Table.grid(padding=(0, 2))
        table.add_column(style=f"bold {palette.primary}", overflow="fold")
        table.add_column(ratio=1, overflow="fold")
        table.add_row(Text("@  /"), Text("Find files, prompts, or skills · Tab accepts a match"))
        table.add_row(
            Text("↑ ↓  /  ← →"), Text("Skills & Prompts: browse / switch sections · Enter inserts")
        )
        table.add_row(Text("Space"), Text("File tree: mark files or folders · Ctrl+Enter inserts"))
        table.add_row(Text("Ctrl+G"), Text("File tree: use highlighted folder for @ search"))
        table.add_row(
            Text("F4  F5  F8"), Text("Use selected text, or the full draft without a selection")
        )
        table.add_row(
            Text("Ctrl+C  Cmd+C"), Text("Copy selected text verbatim if forwarded by the terminal")
        )
        rows = sorted(grouped.items(), key=lambda row: row[0][0] is not self.app)
        for (_, _, description), keys in rows:
            table.add_row(Text("  ".join(dict.fromkeys(keys))), Text(description))

        with VerticalScroll(id="keymap-scroll"):
            yield Static(table, id="keymap-table")
