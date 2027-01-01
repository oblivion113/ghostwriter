from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.geometry import Size
from textual.widgets import Static

from .themes import ThemePalette, get_palette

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
