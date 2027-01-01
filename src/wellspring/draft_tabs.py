from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Literal

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label

from .model import Draft
from .storage import DraftWorkspace

MAX_DRAFT_TABS = 9


class DraftTab(Button):
    def __init__(
        self,
        index: int,
        *,
        title: str = "",
        text: str = "",
        current: bool = False,
    ) -> None:
        super().__init__(
            str(index + 1),
            id=f"draft-tab-{index + 1}",
            classes="ghost-button draft-tab current" if current else "ghost-button draft-tab",
            compact=True,
            flat=True,
        )
        self.index = index
        self.caption = ""
        self.set_caption(title, text)

    def set_caption(self, title: str, text: str) -> None:
        caption = title or text[:64].partition("\n")[0].strip() or "Untitled"
        if caption != self.caption:
            self.caption = caption
            self.tooltip = Text(caption)
            self.update_label()

    def update_label(self) -> None:
        label = str(self.index + 1)
        if self.size.width > 4:
            label += f"  {self.caption}"
        self.label = Text(label)

    def on_resize(self) -> None:
        self.update_label()


class TabMenuButton(Button):
    def __init__(self, index: int) -> None:
        super().__init__(
            "…",
            id=f"draft-tab-menu-{index + 1}",
            classes="ghost-button tab-menu-btn",
            compact=True,
            flat=True,
            tooltip="Rename or delete this draft",
        )
        self.index = index


class DraftTabItem(Horizontal):
    def __init__(self, index: int, *, current: bool) -> None:
        super().__init__(
            id=f"draft-tab-item-{index + 1}",
            classes="draft-tab-item current" if current else "draft-tab-item",
        )
        self.index = index


class DraftTabs(ScrollableContainer, can_focus=False):
    def __init__(self, workspace: DraftWorkspace) -> None:
        super().__init__(id="draft-tabs")
        self.workspace = workspace

    def compose(self) -> ComposeResult:
        for index, draft in enumerate(self.workspace.drafts):
            active = index == self.workspace.active
            with DraftTabItem(index, current=active):
                yield DraftTab(index, title=draft.title, text=draft.text, current=active)
                yield TabMenuButton(index)
        with Horizontal(id="tab-tools"):
            at_limit = len(self.workspace.drafts) >= MAX_DRAFT_TABS
            yield Button(
                "+",
                id="new-draft",
                classes="ghost-button",
                compact=True,
                flat=True,
                disabled=at_limit,
                tooltip=(
                    f"Maximum of {MAX_DRAFT_TABS} drafts reached"
                    if at_limit
                    else "New draft (Ctrl+N)"
                ),
            )

    def on_mount(self) -> None:
        self._arrange_tabs()

    def _sync_captions(self) -> None:
        items = list(self.query(DraftTabItem))
        for item, draft in zip(items, self.workspace.drafts, strict=True):
            active = item.index == self.workspace.active
            item.set_class(active, "current")
            tab = item.query_one(DraftTab)
            tab.set_class(active, "current")
            tab.set_caption(draft.title, draft.text)

    def sync(self) -> None:
        items = list(self.query(DraftTabItem))
        if len(items) != len(self.workspace.drafts):
            self.refresh(recompose=True)
            self.call_after_refresh(self._arrange_tabs)
            return
        self._sync_captions()
        self._arrange_tabs()

    def on_resize(self) -> None:
        self._arrange_tabs()

    def _arrange_tabs(self) -> None:
        vertical = self.size.height > 1
        # Pin the new-draft control only when the tabs would push it out of view.
        if vertical:
            overflowing = len(self.workspace.drafts) * 4 + 3 > self.size.height
        else:
            overflowing = len(self.workspace.drafts) * 17 + 4 > self.size.width
        self.set_class(overflowing, "overflowing")
        new_btn = self.query_one("#new-draft", Button)
        at_limit = len(self.workspace.drafts) >= MAX_DRAFT_TABS
        new_btn.disabled = at_limit
        new_btn.label = "+  New draft" if vertical else "+"
        new_btn.tooltip = (
            f"Maximum of {MAX_DRAFT_TABS} drafts reached"
            if at_limit
            else "New draft (Ctrl+N)"
        )
        current = self.query(".draft-tab-item.current")
        if current:
            self.call_after_refresh(current.first().scroll_visible, animate=False)


@dataclass(frozen=True)
class TabChoice:
    action: Literal["rename", "close"]
    title: str = ""


class TabOptions(ModalScreen[TabChoice | None]):
    AUTO_FOCUS = "#draft-title"
    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "dismiss", show=False)]

    def __init__(self, draft: Draft, number: int) -> None:
        super().__init__()
        self.draft = draft
        self.number = number

    def compose(self) -> ComposeResult:
        with Vertical(id="tab-dialog"):
            yield Label(f"Draft {self.number} · Options", classes="dialog-title")
            yield Input(
                self.draft.title,
                placeholder="Use the first line",
                id="draft-title",
                max_length=64,
                compact=True,
            )
            with HorizontalScroll(classes="dialog-actions", can_focus=False):
                for key, label, style in (
                    ("save-title", "Rename", "primary-action"),
                    ("close-draft", "Delete", "danger-action"),
                    ("cancel-tab", "Cancel", ""),
                ):
                    yield Button(
                        label, id=key, classes=f"tool-button {style}", compact=True, flat=True
                    )

    @on(Input.Submitted)
    @on(Button.Pressed, "#save-title")
    def save(self) -> None:
        self.dismiss(TabChoice("rename", self.query_one(Input).value.strip()))

    @on(Button.Pressed, "#cancel-tab")
    def cancel(self) -> None:
        self.dismiss()

    @on(Button.Pressed, "#close-draft")
    def close_draft(self, event: Button.Pressed) -> None:
        if self.draft.text and not event.button.has_class("confirm"):
            event.button.add_class("confirm")
            event.button.label = "Discard?"
            return
        self.dismiss(TabChoice("close"))
