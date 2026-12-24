from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Literal

from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import HorizontalScroll, VerticalScroll
from textual.widgets import Button, Input, Label, OptionList, Static, TextArea
from textual.widgets.option_list import Option

from .config import GhostwriterConfig
from .prompt_templates import PromptTemplate
from .settings_screens import SettingsPopup
from .skills import Skill
from .themes import ThemePalette, build_text_area_theme, get_palette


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


class FolderSettingsScreen(SettingsPopup[None]):
    AUTO_FOCUS = "#prompts-path"
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "save", "Save folders", priority=True)
    ]

    def __init__(
        self, config: GhostwriterConfig, save: Callable[[dict[str, object]], None]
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
