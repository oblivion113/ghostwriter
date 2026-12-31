from __future__ import annotations

import io
import unicodedata

from textual._wrap import compute_wrap_offsets
from textual.document._wrapped_document import WrappedDocument, get_tab_widths


def _is_wide_character(character: str) -> bool:
    return not character.isspace() and unicodedata.east_asian_width(character) in {"W", "F"}


def natural_wrap_offsets(text: str, width: int, tab_size: int) -> list[int]:
    """Wrap prose at spaces and between wide characters without changing its text."""
    if not width or len(text) < 2 or text.isascii():
        return compute_wrap_offsets(text, width, tab_size)

    if not any(_is_wide_character(character) for character in text):
        return compute_wrap_offsets(text, width, tab_size)

    virtual = io.StringIO()
    previous = text[0]
    virtual.write(previous)
    inserted_separator = False
    for character in text[1:]:
        if (
            not previous.isspace()
            and not character.isspace()
            and (_is_wide_character(previous) or _is_wide_character(character))
        ):
            # File Separator is regex whitespace with zero terminal-cell width. It exposes
            # a line-break opportunity to Textual without affecting measured width.
            virtual.write("\x1c")
            inserted_separator = True
        virtual.write(character)
        previous = character

    if not inserted_separator:
        return compute_wrap_offsets(text, width, tab_size)

    virtual_text = virtual.getvalue()
    source_offsets: list[int] = []
    previous_offset = 0
    separator_count = 0
    for offset in compute_wrap_offsets(virtual_text, width, tab_size):
        separator_count += virtual_text.count("\x1c", previous_offset, offset)
        source_offset = offset - separator_count
        if 0 < source_offset < len(text) and (
            not source_offsets or source_offsets[-1] != source_offset
        ):
            source_offsets.append(source_offset)
        previous_offset = offset
    return source_offsets


class NaturalWrappedDocument(WrappedDocument):
    """Textual's incremental wrapped document with East Asian break opportunities."""

    def _update_offsets(self, first_line: int, last_line: int) -> None:
        if not self.document.lines:
            return
        first_line = max(0, first_line)
        last_line = min(last_line, self.document.line_count - 1)
        cumulative_shift = 0
        for line_index in range(first_line, last_line + 1):
            line = self.document.get_line(line_index)
            if cumulative_shift:
                self._line_index_to_offsets[line_index] = [
                    offset + cumulative_shift
                    for offset in self._line_index_to_offsets[line_index]
                ]
            if line.isascii():
                continue
            offsets = natural_wrap_offsets(line, self._width, self._tab_width)
            if offsets == self._wrap_offsets[line_index]:
                continue

            previous_height = len(self._wrap_offsets[line_index]) + 1
            next_height = len(offsets) + 1
            first_offset = self._line_index_to_offsets[line_index][0]
            self._wrap_offsets[line_index] = offsets
            self._offset_to_line_info[first_offset : first_offset + previous_height] = [
                (line_index, section) for section in range(next_height)
            ]
            self._line_index_to_offsets[line_index] = list(
                range(first_offset, first_offset + next_height)
            )
            cumulative_shift += next_height - previous_height

        # Apply the net offset delta to all trailing lines in one O(N) pass.
        if cumulative_shift:
            for following_line in range(last_line + 1, self.document.line_count):
                self._line_index_to_offsets[following_line] = [
                    offset + cumulative_shift
                    for offset in self._line_index_to_offsets[following_line]
                ]

    def wrap(self, width: int, tab_width: int | None = None) -> None:
        """Single-pass wrap avoiding duplicate wrap_offsets work and O(N^2) shifts."""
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
            tab_sections = get_tab_widths(line, active_tab_width)
            if not width:
                wrap_offsets: list[int] = []
            elif line.isascii():
                wrap_offsets = compute_wrap_offsets(
                    line,
                    width,
                    tab_size=active_tab_width,
                    precomputed_tab_sections=tab_sections,
                )
            else:
                wrap_offsets = natural_wrap_offsets(line, width, active_tab_width)
            append_line_tab_widths([section_width for _, section_width in tab_sections])
            append_wrap_offset(wrap_offsets)
            offsets_for_line = list(range(current_offset, current_offset + len(wrap_offsets) + 1))
            append_line_offsets(offsets_for_line)
            for section_y_offset in range(len(wrap_offsets) + 1):
                append_line_info((line_index, section_y_offset))
            current_offset += len(wrap_offsets) + 1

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
        super().wrap_range(start, old_end, new_end)
        self._update_offsets(min(start[0], new_end[0]), max(start[0], new_end[0]))
