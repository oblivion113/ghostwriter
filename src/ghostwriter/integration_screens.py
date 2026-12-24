from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Checkbox, Static

from .integrations import HarnessStatus
from .settings_screens import SettingsPopup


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
                "Ghostwriter detects installed tools on this machine but never changes "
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
                'Set VISUAL="ghostwriter-edit" or EDITOR="ghostwriter-edit" in your shell profile.',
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
        desired: dict[str, bool] = {}
        for status in self.statuses:
            if not status.detected:
                continue
            checkbox = self.query_one(f"#integration-{status.id}", Checkbox)
            desired[status.id] = checkbox.value
        self.dismiss(desired)

    @on(Button.Pressed, "#integrations-apply")
    def apply_pressed(self) -> None:
        self._apply()
