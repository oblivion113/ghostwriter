from __future__ import annotations

from wellspring.themes import (
    DEFAULT_THEME,
    THEME_PALETTES,
    UI_THEMES,
    build_text_area_theme,
    build_textual_theme,
    get_palette,
)


def test_theme_palettes_build_valid_textual_and_text_area_themes() -> None:
    assert DEFAULT_THEME in UI_THEMES
    assert get_palette("nonexistent").name == DEFAULT_THEME

    for palette in THEME_PALETTES:
        textual_theme = build_textual_theme(palette)
        assert textual_theme.name == palette.name
        assert textual_theme.dark is palette.dark
        assert textual_theme.ansi is (palette.name == DEFAULT_THEME)
        if palette.name == DEFAULT_THEME:
            assert textual_theme.variables["ws-canvas"] == "ansi_default"
            assert build_text_area_theme(palette, workspace=True).base_style.bgcolor.name == "default"
        else:
            assert textual_theme.variables["ws-canvas"] == palette.canvas
            assert build_text_area_theme(palette, workspace=True).base_style.bgcolor.name != "default"
