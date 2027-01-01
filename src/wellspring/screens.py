from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from inspect import isawaitable
from pathlib import Path
from typing import ClassVar, Literal

from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.events import Resize
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Checkbox,
    DirectoryTree,
    Input,
    Label,
    OptionList,
    Static,
    TextArea,
)
from textual.widgets.option_list import Option
from textual.widgets.tree import TreeNode

from .config import WellspringConfig
from .integrations import HarnessStatus
from .library import PromptTemplate, Skill
from .themes import ThemePalette, build_text_area_theme, get_palette
from .widgets import uses_stacked_layout


class SettingsPopup[Result](ModalScreen[Result]):
    """Centered modal popup that keeps navigation visible while its body scrolls."""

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


class IntegrationsScreen(SettingsPopup[dict[str, bool] | None]):
    """Opt-in selector for configuring detected coding-tool integrations."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "apply", "Apply changes", priority=True),
    ]

    def __init__(self, statuses: Sequence[HarnessStatus]) -> None:
        super().__init__("Integrations")
        self.statuses = tuple(statuses)

    @staticmethod
    def _checkbox_label(status: HarnessStatus) -> str:
        if status.configured:
            tag = "Detected · Configured"
        elif status.detected:
            tag = "Detected · Not configured"
        else:
            tag = "Not installed"
        return f"{status.name}  [{tag}]"

    def compose_body(self) -> ComposeResult:
        with VerticalScroll(classes="settings-body", can_focus=False):
            yield Static(
                "Wellspring detects installed tools on this machine but never changes "
                "their settings until you check them and choose Apply.",
                classes="dialog-help",
            )
            for status in self.statuses:
                yield Checkbox(
                    self._checkbox_label(status),
                    value=status.configured,
                    disabled=not status.detected,
                    id=f"integration-{status.id}",
                    classes="integration-checkbox",
                    compact=True,
                )
                yield Static(
                    f"{status.summary}\n{status.detail}",
                    classes="integration-detail",
                    markup=False,
                )
            yield Static(
                "Other CLIs (Ctrl+G external editor)\n"
                'Set VISUAL="wellspring-edit" or EDITOR="wellspring-edit" in your shell profile.',
                classes="integration-note",
                markup=False,
            )
            with Horizontal(classes="dialog-actions"):
                yield Button(
                    "Apply",
                    id="integrations-apply",
                    classes="tool-button primary-action",
                    compact=True,
                    flat=True,
                )

    def action_apply(self) -> None:
        self._apply()

    def _apply(self) -> None:
        desired = {
            status.id: self.query_one(f"#integration-{status.id}", Checkbox).value
            for status in self.statuses
            if status.detected
        }
        self.dismiss(desired)

    @on(Button.Pressed, "#integrations-apply")
    def apply_pressed(self) -> None:
        self._apply()


class FolderSettingsScreen(SettingsPopup[None]):
    AUTO_FOCUS = "#prompts-path"
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "save", "Save folders", priority=True)
    ]

    def __init__(
        self, config: WellspringConfig, save: Callable[[dict[str, object]], None]
    ) -> None:
        super().__init__("Customize folders")
        self.config = config
        self.save_folders = save

    def compose_body(self) -> ComposeResult:
        yield Label("Prompt folder", classes="section-title")
        yield Input(str(self.config.prompt_templates.directory), id="prompts-path", compact=True)
        yield Label("Global skill folders", classes="section-title")
        yield Static(
            "One path per line, in priority order. Remove all lines for project skills only.",
            classes="dialog-help",
        )
        yield TextArea(
            "\n".join(map(str, self.config.skill_directories)), id="skill-paths", soft_wrap=False
        )
        with HorizontalScroll(classes="dialog-actions", can_focus=False):
            yield Button(
                "Save",
                id="folders-save",
                classes="tool-button primary-action",
                compact=True,
                flat=True,
            )

    def on_mount(self) -> None:
        area = self.query_one("#skill-paths", TextArea)
        theme = build_text_area_theme(get_palette(self.app.theme))
        area.register_theme(theme)
        area.theme = theme.name

    @on(Button.Pressed, "#folders-save")
    def action_save(self) -> None:
        directory = self.query_one("#prompts-path", Input).value.strip()
        paths = self.query_one("#skill-paths", TextArea).text.splitlines()
        roots = [line.strip() for line in paths if line.strip()]
        changes: dict[str, object] = {}
        if directory != str(self.config.prompt_templates.directory):
            changes["promptTemplates.directory"] = directory
        if roots != list(map(str, self.config.skill_directories)):
            changes["skillDirectories"] = roots
        try:
            if changes:
                self.save_folders(changes)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.notify(f"Could not save folders: {error}", severity="error")
            return
        self.dismiss()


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
                style=Style(bold=True, color=palette.success)
                if checked
                else Style(color=palette.muted),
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
            yield Button(
                "Parent", id="tree-parent", classes="ghost-button", compact=True, flat=True
            )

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


@dataclass(frozen=True, slots=True)
class PromptDecision:
    action: Literal["insert", "expand"]
    template: PromptTemplate | Skill | None = None


class LibraryList(OptionList):
    """Browse both sections as one sequence, without activating rows on click."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("up,k", "step(-1)", show=False),
        Binding("down,j", "step(1)", show=False),
        Binding("left,right", "switch_section", show=False),
    ]

    def on_click(self, event: events.Click) -> None:
        event.prevent_default()
        index = event.style.meta.get("option")
        if index is not None:
            self.highlighted = index
            self.focus()

    def action_step(self, direction: int) -> None:
        index = (self.highlighted or 0) + direction
        if 0 <= index < self.option_count:
            self.highlighted = index
        else:
            self.action_switch_section(direction)

    def action_switch_section(self, direction: int = 1) -> None:
        section = "#prompt-template-list" if self.id == "skill-list" else "#skill-list"
        other = self.screen.query_one(section, LibraryList)
        target = other if other.option_count else self
        target.highlighted = 0 if direction > 0 else target.option_count - 1
        target.focus()


class PromptTemplateScreen(SettingsPopup[PromptDecision | None]):
    BINDINGS: ClassVar[list[Binding]] = [Binding("f3", "expand", "Expand", priority=True)]

    def __init__(
        self,
        templates: list[PromptTemplate],
        directory: Path,
        *,
        skills: Sequence[Skill],
        open_folder: Callable[[Path], None],
    ) -> None:
        super().__init__("Skills & Prompts", back=False)
        self.templates = templates
        self.skills = skills
        self.directory = directory
        self._open_folder_callback = open_folder
        self.selected: PromptTemplate | Skill | None = None
        self.preview: PromptTemplate | Skill | None = None

    def compose_body(self) -> ComposeResult:
        yield Label(
            f"SKILLS  [dim]{len(self.skills)}[/]", id="skills-title", classes="section-title"
        )
        yield LibraryList(id="skill-list", markup=False, compact=True)
        yield Static("No skills found. Check Settings → Customize folders.", id="skill-empty")
        yield Label(
            f"PROMPTS  [dim]{len(self.templates)}[/]", id="prompts-title", classes="section-title"
        )
        yield LibraryList(id="prompt-template-list", markup=False, compact=True)
        yield Static(
            "No templates yet. Add a Markdown file in the prompt folder.",
            id="prompt-template-empty",
        )
        with VerticalScroll(id="metadata-scroll", can_focus=False):
            yield Static("", id="library-metadata", markup=False)
        with HorizontalScroll(classes="dialog-actions", can_focus=False):
            for name, title, classes in (
                ("insert", "Insert", "tool-button primary-action"),
                ("expand", "Expand", "tool-button"),
                ("open-folder", "Prompt folder", "tool-button"),
            ):
                yield Button(
                    title,
                    id=f"prompt-template-{name}",
                    classes=classes,
                    compact=True,
                    flat=True,
                )

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.height < 25, "library-short")

    def on_mount(self) -> None:
        palette = get_palette(self.app.theme)
        first = None
        for prefix, items in (("skill", self.skills), ("prompt-template", self.templates)):
            options = self.query_one(f"#{prefix}-list", LibraryList)
            options.add_options(Option(self._label(item, palette), id=item.name) for item in items)
            options.display = bool(items)
            self.query_one(f"#{prefix}-empty").display = not items
            if items and first is None:
                first = options
        self.set_class(bool(self.skills and self.templates), "both-sections")
        if first is not None:
            first.highlighted = 0
            first.focus()
        else:
            self.query_one("#metadata-scroll").display = False
            self.query_one("#prompt-template-insert", Button).disabled = True
            self.query_one("#prompt-template-open-folder").focus()

    @staticmethod
    def _label(item: PromptTemplate | Skill, palette: ThemePalette) -> Text:
        label = Text(no_wrap=True, overflow="ellipsis")
        skill = isinstance(item, Skill)
        label.append(
            item.name,
            style=Style(bold=True, color=palette.success if skill else palette.warning),
        )
        if isinstance(item, Skill):
            mode = {
                (True, True): "User + model",
                (True, False): "User only",
                (False, True): "Model only",
                (False, False): "Disabled",
            }
            label.append(
                f"    {item.scope}  ·  {mode[item.user_invocable, item.model_invocable]}",
                style=Style(color=palette.muted),
            )
        label.append("\n")
        label.append(" ".join(item.description.split()) or " ", style=Style(color=palette.muted))
        return label

    def _item(self, options: OptionList, index: int) -> PromptTemplate | Skill:
        return (self.templates if options.id == "prompt-template-list" else self.skills)[index]

    def _show_metadata(self, item: PromptTemplate | Skill) -> None:
        if self.preview is item:
            return
        self.preview = item
        palette = get_palette(self.app.theme)
        panel = self.query_one("#metadata-scroll", VerticalScroll)
        reference = item.token if isinstance(item, Skill) else item.reference
        title = Text(" DETAILS   ")
        title.append(
            reference,
            style=palette.success if isinstance(item, Skill) else palette.warning,
        )
        title.append(" ")
        panel.border_title = title
        text = Text(item.frontmatter or item.description)
        text.highlight_regex(r"(?m)^[\w-]+:", style=f"bold {palette.secondary}")
        if text:
            text.append("\n")
        text.append(str(item.path) if item.path else "", style=palette.muted)
        self.query_one("#library-metadata", Static).update(text)
        panel.scroll_home(animate=False)

    def _select(self, item: PromptTemplate | Skill) -> None:
        self.selected = item
        self.query_one("#prompt-template-insert", Button).disabled = (
            isinstance(item, Skill) and not item.user_invocable
        )
        self._show_metadata(item)

    @on(events.DescendantFocus)
    def list_focused(self, event: events.DescendantFocus) -> None:
        options = event.widget
        if isinstance(options, LibraryList) and options.option_count:
            for other in self.query(LibraryList):
                if other is not options:
                    other.highlighted = None
            if options.highlighted is None:
                options.highlighted = 0
            self._select(self._item(options, options.highlighted))

    @on(OptionList.OptionHighlighted)
    def highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.highlighted == event.option_index:
            self._select(self._item(event.option_list, event.option_index))

    @on(events.MouseMove)
    def hovered(self, event: events.MouseMove) -> None:
        index = event.style.meta.get("option")
        if isinstance(event.widget, LibraryList) and isinstance(index, int):
            self._show_metadata(self._item(event.widget, index))
        elif isinstance(event.widget, Button) and self.selected:
            self._show_metadata(self.selected)

    @on(OptionList.OptionSelected)
    def selected_option(self, event: OptionList.OptionSelected) -> None:
        self._select(self._item(event.option_list, event.option_index))
        self.insert_selected()

    @on(Button.Pressed, "#prompt-template-expand")
    def action_expand(self) -> None:
        self.dismiss(PromptDecision("expand"))

    @on(Button.Pressed, "#prompt-template-insert")
    def insert_selected(self) -> None:
        if self.selected and not self.query_one("#prompt-template-insert", Button).disabled:
            self.dismiss(PromptDecision("insert", self.selected))

    @on(Button.Pressed, "#prompt-template-open-folder")
    def open_prompts(self) -> None:
        try:
            self._open_folder_callback(self.directory)
        except OSError as error:
            self.notify(f"Could not open Prompt folder: {error}", severity="error")
