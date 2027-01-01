from __future__ import annotations

import unicodedata

from rich.cells import get_character_cell_size
from textual._cells import cell_len
from textual._wrap import compute_wrap_offsets
from textual.document._wrapped_document import WrappedDocument, get_tab_widths
from textual.geometry import clamp


def _is_wide_character(character: str) -> bool:
    return not character.isspace() and unicodedata.east_asian_width(character) in {"W", "F"}


def _fold_word(
    text: str,
    start: int,
    end: int,
    width: int,
    cell_offset: int,
    breaks: list[int],
) -> int:
    """Place a non-whitespace word [start, end), folding it across lines if wider than width."""
    word = text[start:end]
    word_width = end - start if word.isascii() else cell_len(word)
    if cell_offset + word_width <= width:
        return cell_offset + word_width

    if word_width <= width:
        if cell_offset and start:
            breaks.append(start)
        return word_width

    # Word exceeds width: start on a fresh line if needed, then fold character-by-character.
    if cell_offset and start:
        breaks.append(start)
        cell_offset = 0
    _char_width = get_character_cell_size
    for index in range(start, end):
        ch = text[index]
        cw = 1 if ch < "\x7f" else _char_width(ch)
        if cell_offset + cw > width and cell_offset:
            breaks.append(index)
            cell_offset = cw
        else:
            cell_offset += cw
    return cell_offset


def natural_wrap_offsets(
    text: str,
    width: int,
    tab_size: int,
    *,
    precomputed_tab_sections: list[tuple[str, int]] | None = None,
) -> list[int]:
    """Wrap prose at spaces and wide-character boundaries in a single pass."""
    if not width or len(text) < 2:
        return []
    if text.isascii():
        return compute_wrap_offsets(
            text,
            width,
            tab_size,
            precomputed_tab_sections=precomputed_tab_sections,
        )

    # Fast check: if there are no wide characters or tabs need Textual's full tab expansion,
    # handle wide-free lines directly with Textual's wrapper.
    _eaw = unicodedata.east_asian_width
    has_wide = False
    for ch in text:
        if ch >= "\u1100" and _eaw(ch) in {"W", "F"}:
            has_wide = True
            break
    if not has_wide:
        return compute_wrap_offsets(
            text,
            width,
            tab_size,
            precomputed_tab_sections=precomputed_tab_sections,
        )

    # Compute per-tab widths only when tabs are actually present.
    has_tabs = "\t" in text
    tab_widths: list[int] | None = None
    tab_index = 0
    if has_tabs:
        tab_sections = precomputed_tab_sections or get_tab_widths(text, min(tab_size, width))
        tab_widths = [w for _, w in tab_sections]

    breaks: list[int] = []
    append_break = breaks.append
    _char_width = get_character_cell_size
    n = len(text)
    i = 0
    cell_offset = 0

    while i < n:
        ch = text[i]

        # 1. Whitespace run (spaces/tabs). Keep attached to current line if it fits;
        #    if whitespace overflows, break at the start of the whitespace run.
        if ch.isspace():
            ws_start = i
            ws_width = 0
            while i < n and text[i].isspace():
                c = text[i]
                if c == "\t" and tab_widths is not None:
                    ws_width += tab_widths[tab_index] if tab_index < len(tab_widths) else tab_size
                    tab_index += 1
                else:
                    ws_width += 1 if c < "\x7f" else _char_width(c)
                i += 1
            if cell_offset + ws_width <= width:
                cell_offset += ws_width
            elif ws_width <= width:
                if cell_offset and ws_start:
                    append_break(ws_start)
                cell_offset = ws_width
            else:
                # Very long whitespace run: advance within width.
                if cell_offset and ws_start:
                    append_break(ws_start)
                    cell_offset = 0
                cell_offset = ws_width % width
            continue

        # 2. Wide character (East Asian W/F): each character is an independent break unit.
        if ch >= "\u1100" and _eaw(ch) in {"W", "F"}:
            cw = _char_width(ch)
            if cell_offset + cw > width and cell_offset:
                append_break(i)
                cell_offset = cw
            else:
                cell_offset += cw
            i += 1
            continue

        # 3. Narrow non-whitespace word (ASCII or non-wide Unicode): keep intact unless > width.
        word_start = i
        i += 1
        while i < n:
            c = text[i]
            if c.isspace() or (c >= "\u1100" and _eaw(c) in {"W", "F"}):
                break
            i += 1
        cell_offset = _fold_word(text, word_start, i, width, cell_offset, breaks)

    return breaks


class NaturalWrappedDocument(WrappedDocument):
    """Textual's incremental wrapped document with single-pass East Asian break opportunities."""

    def _compute_line_wrap(
        self,
        line: str,
        width: int,
        tab_width: int,
    ) -> tuple[list[int], list[int]]:
        tab_sections = get_tab_widths(line, tab_width)
        if not width:
            offsets: list[int] = []
        else:
            offsets = natural_wrap_offsets(
                line,
                width,
                tab_width,
                precomputed_tab_sections=tab_sections,
            )
        return offsets, [section_width for _, section_width in tab_sections]

    def wrap(self, width: int, tab_width: int | None = None) -> None:
        """Single-pass full wrap avoiding duplicate wrap_offsets work."""
        self._width = width
        if tab_width:
            self._tab_width = tab_width

        new_wrap_offsets: list[list[int]] = []
        offset_to_line_info: list[tuple[int, int]] = []
        line_index_to_offsets: list[list[int]] = []
        line_tab_widths: list[list[int]] = []

        append_wrap_offset = new_wrap_offsets.append
        append_line_info = offset_to_line_info.append
        append_line_offsets = line_index_to_offsets.append
        append_line_tab_widths = line_tab_widths.append

        current_offset = 0
        active_tab_width = self._tab_width
        for line_index, line in enumerate(self.document.lines):
            wrap_offsets, tab_widths = self._compute_line_wrap(line, width, active_tab_width)
            append_line_tab_widths(tab_widths)
            append_wrap_offset(wrap_offsets)
            section_count = len(wrap_offsets) + 1
            append_line_offsets(list(range(current_offset, current_offset + section_count)))
            for section_y_offset in range(section_count):
                append_line_info((line_index, section_y_offset))
            current_offset += section_count

        self._wrap_offsets = new_wrap_offsets
        self._offset_to_line_info = offset_to_line_info
        self._line_index_to_offsets = line_index_to_offsets
        self._tab_width_cache = line_tab_widths

    def wrap_range(
        self,
        start: tuple[int, int],
        old_end: tuple[int, int],
        new_end: tuple[int, int],
    ) -> None:
        """Incrementally recompute wrapping in one pass without double-wrapping edited lines."""
        old_max_index = len(self._line_index_to_offsets) - 1
        new_max_index = self.document.line_count - 1
        if old_max_index < 0 or new_max_index < 0:
            self.wrap(self._width, self._tab_width)
            return

        start_line = clamp(start[0], 0, min(old_max_index, new_max_index))
        old_end_line = clamp(old_end[0], 0, old_max_index)
        new_end_line = clamp(new_end[0], 0, new_max_index)

        top_line, old_bottom_line = sorted((start_line, old_end_line))
        new_bottom_line = max(start_line, new_end_line)

        top_y_offset = self._line_index_to_offsets[top_line][0]
        old_bottom_y_offset = self._line_index_to_offsets[old_bottom_line][-1]

        new_lines = self.document.lines[top_line : new_bottom_line + 1]
        new_wrap_offsets: list[list[int]] = []
        new_line_index_to_offsets: list[list[int]] = []
        new_offset_to_line_info: list[tuple[int, int]] = []
        new_tab_widths: list[list[int]] = []

        width = self._width
        tab_width = self._tab_width
        current_y = top_y_offset
        for line_index, line in enumerate(new_lines, top_line):
            wrap_offsets, tab_widths = self._compute_line_wrap(line, width, tab_width)
            new_tab_widths.append(tab_widths)
            new_wrap_offsets.append(wrap_offsets)
            section_count = len(wrap_offsets) + 1
            new_line_index_to_offsets.append(list(range(current_y, current_y + section_count)))
            for section_offset in range(section_count):
                new_offset_to_line_info.append((line_index, section_offset))
            current_y += section_count

        self._offset_to_line_info[top_y_offset : old_bottom_y_offset + 1] = new_offset_to_line_info
        self._line_index_to_offsets[top_line : old_bottom_line + 1] = new_line_index_to_offsets
        self._tab_width_cache[top_line : old_bottom_line + 1] = new_tab_widths
        self._wrap_offsets[top_line : old_bottom_line + 1] = new_wrap_offsets

        old_height = old_bottom_y_offset - top_y_offset + 1
        new_height = len(new_offset_to_line_info)
        offset_shift = new_height - old_height
        line_shift = new_bottom_line - old_bottom_line

        if line_shift:
            for y_offset in range(top_y_offset + new_height, len(self._offset_to_line_info)):
                old_line_index, section_offset = self._offset_to_line_info[y_offset]
                self._offset_to_line_info[y_offset] = (old_line_index + line_shift, section_offset)

        if offset_shift:
            for line_index in range(top_line + len(new_lines), len(self._line_index_to_offsets)):
                self._line_index_to_offsets[line_index] = [
                    offset + offset_shift for offset in self._line_index_to_offsets[line_index]
                ]
