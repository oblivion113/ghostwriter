from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar, Literal

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, Select, Static, TextArea

from wellspring.config import RewriteApiConfig, RewriteConfig
from wellspring.screens import SettingsPopup
from wellspring.themes import build_text_area_theme, get_palette

from .service import RewriteOptions


class ApiSettingsScreen(SettingsPopup[None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "save", "Save API settings", priority=True),
    ]

    def __init__(
        self,
        config: RewriteApiConfig,
        save: Callable[[RewriteApiConfig], None],
    ) -> None:
        super().__init__("Rewrite API")
        self.config = config
        self.save_config = save

    def compose_body(self) -> ComposeResult:
        with VerticalScroll(classes="settings-body", can_focus=False):
            yield Static(
                "Chat Completions-compatible API for translation and tidying.",
                classes="dialog-help",
            )
            yield Label("Base URL")
            yield Input(self.config.base_url, id="api-base-url")
            yield Label("Model")
            yield Input(self.config.model, id="api-model")
            yield Label("API key")
            yield Input(self.config.api_key, password=True, id="api-key")
            yield Static(
                f"Blank uses {self.config.api_key_env or 'no environment variable'}. "
                "A saved key is local plaintext, not encrypted.",
                classes="dialog-help",
                markup=False,
            )
            with Horizontal(classes="dialog-actions"):
                yield Button(
                    "Save",
                    id="api-save",
                    classes="tool-button primary-action",
                    compact=True,
                    flat=True,
                )

    def on_mount(self) -> None:
        self.query_one("#api-key", Input).focus()

    @on(Button.Pressed, "#api-save")
    def action_save(self) -> None:
        data = self.config.to_dict()
        data.update(
            {
                "baseUrl": self.query_one("#api-base-url", Input).value,
                "model": self.query_one("#api-model", Input).value,
                "apiKey": self.query_one("#api-key", Input).value,
            }
        )
        try:
            config = RewriteApiConfig.from_dict(data)
            self.save_config(config)
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not save API settings: {error}", severity="error")
            return
        self.dismiss()


class RewriteConfigScreen(ModalScreen[RewriteOptions | None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "start", "Run rewrite", priority=True),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        defaults: RewriteOptions,
        config: RewriteConfig | None = None,
    ) -> None:
        super().__init__()
        self.defaults = defaults
        self.config = config or RewriteConfig()

    def compose(self) -> ComposeResult:
        target_language = (
            self.defaults.target_language
            if self.defaults.target_language in self.config.target_languages
            else self.config.default_target_language
        )
        with VerticalScroll(id="rewrite-config-dialog"):
            yield Label("TRANSLATE / TIDY", classes="dialog-title")
            yield Static(
                "Choose Translate, Tidy, or both. Both default to English. "
                "Configure the model via Settings → Configure rewrite API.",
                classes="dialog-help",
            )
            with Horizontal(classes="checkbox-row"):
                yield Checkbox(
                    "Translate",
                    self.defaults.translate,
                    id="rewrite-translate",
                    compact=True,
                )
                yield Checkbox(
                    "Tidy and structure",
                    self.defaults.tidy,
                    id="rewrite-tidy",
                    compact=True,
                )
            yield Label("Source language", classes="field-label")
            yield Input(self.defaults.source_language, id="rewrite-source", compact=True)
            yield Label("Output language (both modes)", classes="field-label")
            yield Select(
                [(language, language) for language in self.config.target_languages],
                value=target_language,
                allow_blank=False,
                id="rewrite-target",
                compact=True,
            )
            with Horizontal(classes="rewrite-meta"):
                yield Label("Rewrite API model", classes="meta-label")
                yield Static(self.config.api.model, id="rewrite-model", markup=False)
            with Horizontal(classes="dialog-actions"):
                yield Button(
                    "Run",
                    id="rewrite-start",
                    classes="tool-button primary-action",
                    compact=True,
                    flat=True,
                )
                yield Button(
                    "Cancel",
                    id="rewrite-cancel",
                    classes="tool-button",
                    compact=True,
                    flat=True,
                )

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_start(self) -> None:
        self._start()

    @on(Button.Pressed, "#rewrite-start")
    def start_button(self) -> None:
        self._start()

    def _start(self) -> None:
        target_value = self.query_one("#rewrite-target", Select).value
        target_language = "" if target_value is Select.NULL else str(target_value)
        options = RewriteOptions(
            translate=self.query_one("#rewrite-translate", Checkbox).value,
            tidy=self.query_one("#rewrite-tidy", Checkbox).value,
            source_language=self.query_one("#rewrite-source", Input).value.strip(),
            target_language=target_language,
            api=self.config.api,
            system_prompt=self.config.system_prompt,
            instructions=self.config.instructions,
            prompt=self.config.prompt,
        )
        try:
            options.validate()
        except ValueError as error:
            self.notify(str(error), severity="warning")
            return
        self.dismiss(options)

    @on(Button.Pressed, "#rewrite-cancel")
    def cancel_button(self) -> None:
        self.dismiss(None)


ReviewAction = Literal["accept", "revise", "reject"]


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    action: ReviewAction
    text: str
    feedback: str = ""


class RewriteReviewScreen(ModalScreen[ReviewDecision]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "confirm", "Accept or revise", priority=True),
        Binding("escape", "reject", "Reject"),
    ]

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="rewrite-review-dialog"):
            yield Label("REVIEW MODEL RESULT", classes="dialog-title")
            yield Static(
                "Edit directly, accept it (Ctrl+Enter), or request a revision with this conversation's history.",
                classes="dialog-help",
            )
            yield TextArea(self.text, id="rewrite-result", soft_wrap=True)
            yield Input(
                placeholder="Revision feedback (for example: preserve the original tone)",
                id="rewrite-feedback",
            )
            with Horizontal(classes="dialog-actions"):
                yield Button(
                    "Accept",
                    id="review-accept",
                    classes="tool-button primary-action",
                    compact=True,
                    flat=True,
                )
                yield Button(
                    "Revise",
                    id="review-revise",
                    classes="tool-button",
                    compact=True,
                    flat=True,
                )
                yield Button(
                    "Reject",
                    id="review-reject",
                    classes="tool-button danger-action",
                    compact=True,
                    flat=True,
                )

    def on_mount(self) -> None:
        area = self.query_one("#rewrite-result", TextArea)
        theme = build_text_area_theme(get_palette(self.app.theme))
        area.register_theme(theme)
        area.theme = theme.name

    def _current_text(self) -> str:
        return self.query_one("#rewrite-result", TextArea).text

    def action_confirm(self) -> None:
        feedback_input = self.query_one("#rewrite-feedback", Input)
        if self.focused is feedback_input and feedback_input.value.strip():
            self.revise()
        else:
            self.accept()

    def action_reject(self) -> None:
        self.dismiss(ReviewDecision("reject", self._current_text()))

    @on(Button.Pressed, "#review-accept")
    def accept(self) -> None:
        self.dismiss(ReviewDecision("accept", self._current_text()))

    @on(Button.Pressed, "#review-revise")
    def revise(self) -> None:
        feedback = self.query_one("#rewrite-feedback", Input).value.strip()
        if not feedback:
            self.notify("Enter revision feedback first", severity="warning")
            return
        self.dismiss(ReviewDecision("revise", self._current_text(), feedback))

    @on(Button.Pressed, "#review-reject")
    def reject(self) -> None:
        self.action_reject()
