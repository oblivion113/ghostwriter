from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from ghostwriter.config import RewriteApiConfig


class ApiSettingsScreen(ModalScreen[None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+enter", "save", "Save API settings", priority=True),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        config: RewriteApiConfig,
        save: Callable[[RewriteApiConfig], None],
    ) -> None:
        super().__init__()
        self.config = config
        self.save_config = save

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="api-settings-dialog"):
            yield Label("REWRITE API", classes="dialog-title")
            yield Static(
                "Chat Completions-compatible API. Independent of the target session.",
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
                    "Save", id="api-save", classes="tool-button primary-action",
                    compact=True, flat=True,
                )
                yield Button("Cancel", id="api-cancel", classes="tool-button", compact=True, flat=True)

    def on_mount(self) -> None:
        self.query_one("#api-key", Input).focus()

    @on(Button.Pressed, "#api-save")
    def action_save(self) -> None:
        data = self.config.to_dict()
        data.update({
            "baseUrl": self.query_one("#api-base-url", Input).value,
            "model": self.query_one("#api-model", Input).value,
            "apiKey": self.query_one("#api-key", Input).value,
        })
        try:
            config = RewriteApiConfig.from_dict(data)
            self.save_config(config)
        except (OSError, TypeError, ValueError) as error:
            self.notify(f"Could not save API settings: {error}", severity="error")
            return
        self.dismiss(None)

    @on(Button.Pressed, "#api-cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)
