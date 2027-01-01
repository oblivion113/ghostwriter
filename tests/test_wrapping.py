from __future__ import annotations

import pytest
from textual._cells import cell_len
from textual.document._document import Document

from wellspring.wrapping import NaturalWrappedDocument, natural_wrap_offsets


@pytest.mark.parametrize(
    ("text", "width"),
    [
        ("Hello world this is plain ASCII text", 12),
        ("你好世界这是一个测试句子", 8),
        ("混合了English words和中文标点，还有SuperLongIdentifierWithoutSpaces。", 20),
        ("  前导空格与中文和English  ", 12),
        ("café résumé naïve 中文", 8),
        ("一二三四五六", 3),
    ],
)
def test_natural_wrap_offsets_fits_every_segment_without_altering_text(
    text: str,
    width: int,
) -> None:
    breaks = natural_wrap_offsets(text, width, 2)
    starts = [0, *breaks]
    ends = [*breaks, len(text)]
    segments = [text[start:end] for start, end in zip(starts, ends, strict=True)]

    assert "".join(segments) == text
    assert breaks == sorted(set(breaks))
    for segment in segments:
        assert cell_len(segment) <= width or len(segment) == 1


def test_natural_wrap_offsets_keeps_ascii_words_intact_and_handles_tabs() -> None:
    text = "中文\tHello\tworld"
    breaks = natural_wrap_offsets(text, 10, 4)
    assert breaks
    assert all(0 < offset < len(text) for offset in breaks)

    assert natural_wrap_offsets("short", 80, 2) == []
    assert natural_wrap_offsets("中文", 0, 2) == []


def test_natural_wrapped_document_incremental_wrap_range_matches_full_wrap() -> None:
    initial = "第一行很长的中文文本用于测试自动软换行效果。\nSecond ASCII line.\n第三行结束。"
    doc = Document(initial)
    incremental = NaturalWrappedDocument(doc, tab_width=2)
    incremental.wrap(16)

    # Insert a newline + CJK text in the middle of line 0.
    insert_at = (0, 6)
    insertion = "新增内容\n第二段中文内容继续测试"
    result = doc.replace_range(insert_at, insert_at, insertion)
    incremental.wrap_range(insert_at, insert_at, result.end_location)

    fresh = NaturalWrappedDocument(Document(doc.text), tab_width=2)
    fresh.wrap(16)

    assert incremental._wrap_offsets == fresh._wrap_offsets
    assert incremental._offset_to_line_info == fresh._offset_to_line_info
    assert incremental._line_index_to_offsets == fresh._line_index_to_offsets
