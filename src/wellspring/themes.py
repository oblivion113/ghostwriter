from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from textual.theme import Theme
    from textual.widgets.text_area import TextAreaTheme


@dataclass(frozen=True, slots=True)
class ThemePalette:
    name: str
    label: str
    description: str
    dark: bool
    canvas: str
    surface: str
    panel: str
    panel_hover: str
    border: str
    hairline: str
    ink: str
    muted: str
    primary: str
    primary_fg: str
    secondary: str
    success: str
    warning: str
    error: str
    btn_bg: str
    btn_fg: str
    btn_hover_bg: str
    badge_bg: str
    badge_fg: str
    cursor_line: str
    selection_bg: str
    table_cursor_bg: str
    scrim: str
    wave: tuple[str, str, str]
    claude: str = "#D77757"
    antigravity: tuple[str, ...] = (
        "#F2922E", "#F37337", "#F1573B", "#E14F59",
        "#DBB131", "#9DC345", "#7CC251", "#5EC187",
        "#43AEAB", "#6BC7A3", "#64B6F7", "#47A8DC",
        "#3D85FC", "#6579E1", "#776AC1", "#995DA8",
    )


THEME_PALETTES: tuple[ThemePalette, ...] = (
    ThemePalette(
        name="obsidian-ink",
        label="Obsidian Ink",
        description="Terminal background & brushed brass · Default dark",
        dark=True,
        canvas="#0E1014",
        surface="#151820",
        panel="#1B1F29",
        panel_hover="#242A37",
        border="#2C3342",
        hairline="#232834",
        ink="#ECE9E2",
        muted="#8B91A0",
        primary="#E3A857",
        primary_fg="#14110B",
        secondary="#7EB2DD",
        success="#79C99E",
        warning="#E8B968",
        error="#E07A6B",
        btn_bg="#212633",
        btn_fg="#D4D7DF",
        btn_hover_bg="#2B3242",
        badge_bg="#2A2419",
        badge_fg="#E8BA73",
        cursor_line="#1C202B",
        selection_bg="#362E22",
        table_cursor_bg="#252C3B",
        scrim="#05070Bbb",
        wave=("#2855AC", "#328DE0", "#53D5D6"),
    ),
    ThemePalette(
        name="sumi-jade",
        label="Sumi Jade",
        description="Deep sumi ink & celadon jade",
        dark=True,
        canvas="#0B1113",
        surface="#111A1D",
        panel="#162226",
        panel_hover="#1F2F34",
        border="#283B41",
        hairline="#1E2D32",
        ink="#E4ECEA",
        muted="#7F969A",
        primary="#64D2B8",
        primary_fg="#091714",
        secondary="#79B8DC",
        success="#7BD8A5",
        warning="#E7A96B",
        error="#E27676",
        btn_bg="#1A292E",
        btn_fg="#CFE0DD",
        btn_hover_bg="#24383F",
        badge_bg="#132B28",
        badge_fg="#77DEC6",
        cursor_line="#172327",
        selection_bg="#1E3A36",
        table_cursor_bg="#1E3036",
        scrim="#04080Abb",
        wave=("#225F87", "#249FAE", "#64DCC1"),
    ),
    ThemePalette(
        name="velvet-plum",
        label="Velvet Plum",
        description="Nocturnal aubergine & rose copper",
        dark=True,
        canvas="#121018",
        surface="#191622",
        panel="#211D2C",
        panel_hover="#2C263B",
        border="#362F47",
        hairline="#292336",
        ink="#EDE7F2",
        muted="#948AA6",
        primary="#E09BB5",
        primary_fg="#1A0F15",
        secondary="#A1A7E8",
        success="#86CFA8",
        warning="#E8C37D",
        error="#E57A86",
        btn_bg="#262133",
        btn_fg="#D9D1E3",
        btn_hover_bg="#332C44",
        badge_bg="#301E29",
        badge_fg="#EAAEC4",
        cursor_line="#211D2D",
        selection_bg="#3A2838",
        table_cursor_bg="#2D273D",
        scrim="#08060Cbb",
        wave=("#534DAC", "#647FE0", "#7BD3E5"),
    ),
    ThemePalette(
        name="parchment",
        label="Parchment",
        description="Warm archival paper & vermilion ink · Light",
        dark=False,
        canvas="#EDE7DB",
        surface="#F7F3EA",
        panel="#F1ECE1",
        panel_hover="#E5DEC9",
        border="#CFC6B4",
        hairline="#DCD4C4",
        ink="#221E18",
        muted="#736A5D",
        primary="#B84C2C",
        primary_fg="#FAF6EF",
        secondary="#2C5E8A",
        success="#2C7A58",
        warning="#A06918",
        error="#B83B3B",
        btn_bg="#E5DED0",
        btn_fg="#2F2A22",
        btn_hover_bg="#D9D0BE",
        badge_bg="#E8D5C8",
        badge_fg="#9E3E22",
        cursor_line="#EFE9DC",
        selection_bg="#E8D4C2",
        table_cursor_bg="#E3DAC8",
        scrim="#221E1855",
        wave=("#183F71", "#2375A7", "#32ACB1"),
    ),
)

THEMES_BY_NAME: dict[str, ThemePalette] = {palette.name: palette for palette in THEME_PALETTES}
DEFAULT_THEME = "obsidian-ink"
UI_THEMES: tuple[str, ...] = tuple(palette.name for palette in THEME_PALETTES)

# Map pre-redesign built-in Textual themes to their closest signature palette.
LEGACY_THEME_MAP: dict[str, str] = {
    "textual-dark": "obsidian-ink",
    "gruvbox": "obsidian-ink",
    "nord": "sumi-jade",
    "tokyo-night": "sumi-jade",
    "catppuccin-mocha": "velvet-plum",
    "rose-pine-moon": "velvet-plum",
}


def get_palette(name: str) -> ThemePalette:
    return THEMES_BY_NAME.get(name, THEMES_BY_NAME[DEFAULT_THEME])


def build_textual_theme(palette: ThemePalette) -> Theme:
    from textual.theme import Theme

    return Theme(
        name=palette.name,
        primary=palette.primary,
        secondary=palette.secondary,
        accent=palette.primary,
        warning=palette.warning,
        error=palette.error,
        success=palette.success,
        foreground=palette.ink,
        background=palette.canvas,
        surface=palette.surface,
        panel=palette.panel,
        boost=palette.panel_hover,
        dark=palette.dark,
        ansi=palette.name == DEFAULT_THEME,
        variables={
            "ansi-background": "ansi_default",
            "ansi-foreground": "ansi_default",
            "ws-canvas": "ansi_default" if palette.name == DEFAULT_THEME else palette.canvas,
            "ws-workspace": "ansi_default" if palette.name == DEFAULT_THEME else palette.surface,
            "ws-surface": palette.surface,
            "ws-panel": palette.panel,
            "ws-panel-hover": palette.panel_hover,
            "ws-border": palette.border,
            "ws-hairline": palette.hairline,
            "ws-ink": palette.ink,
            "ws-muted": palette.muted,
            "ws-btn-bg": palette.btn_bg,
            "ws-btn-fg": palette.btn_fg,
            "ws-btn-hover-bg": palette.btn_hover_bg,
            "ws-primary-bg": palette.primary,
            "ws-primary-fg": palette.primary_fg,
            "ws-badge-bg": palette.badge_bg,
            "ws-badge-fg": palette.badge_fg,
            "ws-table-cursor-bg": palette.table_cursor_bg,
            "ws-scrim": palette.scrim,
            "button-color-foreground": palette.primary_fg,
            "button-foreground": palette.btn_fg,
            "border": palette.border,
            "border-blurred": palette.hairline,
            "footer-background": palette.panel,
            "input-cursor-background": palette.primary,
            "input-cursor-foreground": palette.primary_fg,
            "input-selection-background": palette.selection_bg,
            "input-selection-foreground": palette.ink,
            "block-cursor-background": palette.primary,
            "block-cursor-foreground": palette.primary_fg,
            "block-cursor-blurred-background": palette.border,
            "block-cursor-blurred-foreground": palette.ink,
            "block-hover-background": palette.panel_hover,
            "scrollbar": palette.border,
            "scrollbar-hover": palette.muted,
            "scrollbar-active": palette.primary,
            "scrollbar-background": palette.surface,
            "scrollbar-background-hover": palette.surface,
            "scrollbar-background-active": palette.surface,
        },
    )


def build_text_area_theme(palette: ThemePalette, *, workspace: bool = False) -> TextAreaTheme:
    from rich.style import Style
    from textual.widgets.text_area import TextAreaTheme

    native = workspace and palette.name == DEFAULT_THEME
    return TextAreaTheme(
        f"ws-{palette.name}",
        base_style=Style(color=palette.ink, bgcolor="default" if native else palette.surface),
        cursor_style=Style(color=palette.primary_fg, bgcolor=palette.primary),
        cursor_line_style=Style(bgcolor=palette.cursor_line),
        selection_style=Style(color=palette.ink, bgcolor=palette.selection_bg),
    )
