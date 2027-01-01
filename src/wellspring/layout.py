from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.geometry import Size
from textual.widgets import Static

from .themes import ThemePalette


def uses_stacked_layout(size: Size) -> bool:
    """Require a landscape pane, accounting for cells taller than they are wide."""
    return size.width < 95 or size.width * 5 < size.height * 11


class SessionBanner(Horizontal):
    def __init__(self, caller: str | None) -> None:
        super().__init__(id="session-banner")
        self.caller = caller
        self._mark_width = 8 if caller == "Antigravity" else 4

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
        details_width = 40 if self.caller else 34
        available = self.size.width - self._mark_width - details_width - 4
        self.query_one("#session-keys", Static).update(self._key_hints(available))

    def apply_palette(self, palette: ThemePalette) -> None:
        if self.caller == "Antigravity":
            # Antigravity CLI's four-color triangular emblem, themed to the active palette.
            mark = Text()
            mark.append("  ")
            mark.append("◢█", style=palette.error)
            mark.append("█◣", style=palette.warning)
            mark.append("  \n ")
            mark.append("◢", style=palette.secondary)
            mark.append("█◤", style=palette.error)
            mark.append("◥█", style=palette.warning)
            mark.append("◣", style=palette.success)
            mark.append(" \n")
            mark.append("◢█◤", style=palette.secondary)
            mark.append("  ")
            mark.append("◥█◣", style=palette.success)
        elif self.caller == "Pi":
            # Pi's four-cell terminal mark, using the current palette.
            mark = Text()
            mark.append("▀", style=Style(color=palette.error, bgcolor=palette.secondary))
            mark.append("▀█ \n", style=palette.error)
            mark.append("█▀ ", style=palette.secondary)
            mark.append("█", style=palette.primary)
        else:
            drawing = {
                "Claude Code": "▟██▙\n▘▘▝▝",
                None: " ≋≋ \n≋≋≋≋",
            }.get(self.caller, "╭──╮\n╰›─╯")
            mark = Text(drawing, style=palette.primary if self.caller else palette.secondary)
        self._mark_width = max((len(line) for line in mark.plain.splitlines()), default=4)
        self.query_one("#session-mark", Static).update(mark)
