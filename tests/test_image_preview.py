from __future__ import annotations

import asyncio
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PIL import Image
from textual.geometry import Region, Size

from ghostwriter import image_preview
from ghostwriter.app import GhostwriterApp


def test_terminal_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    app = SimpleNamespace(is_headless=False, is_inline=False)
    for key in ("TMUX", "KITTY_WINDOW_ID", "GHOSTTY_RESOURCES_DIR", "GHOSTWRITER_IMAGE_PROTOCOL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("TERM_PROGRAM", "unknown")
    assert not image_preview.supports_kitty(app)
    for program in ("rex", "Ghostty", "kitty"):
        monkeypatch.setenv("TERM_PROGRAM", program)
        assert image_preview.supports_kitty(app)
    monkeypatch.setenv("GHOSTWRITER_IMAGE_PROTOCOL", "none")
    assert not image_preview.supports_kitty(app)
    monkeypatch.setenv("GHOSTWRITER_IMAGE_PROTOCOL", "kitty")
    monkeypatch.setenv("TMUX", "session")
    assert not image_preview.supports_kitty(app)


def test_jpeg_thumbnail_is_a_bounded_chunked_png(tmp_path: Path) -> None:
    source = tmp_path / "photo.jpg"
    Image.effect_noise((640, 480), 100).save(source)
    size, command = image_preview._thumbnail(source, 123, Size(320, 240))
    assert size == Size(320, 240)
    chunks = command.removesuffix("\x1b\\").split("\x1b\\\x1b_G")
    assert len(chunks) > 1
    assert chunks[0].startswith("\x1b_Ga=t,f=100,i=123,")
    payload = ""
    for index, chunk in enumerate(chunks):
        controls, data = chunk.split(";")
        assert "q=2" in controls
        assert f"m={int(index < len(chunks) - 1)}" in controls
        assert 0 < len(data) <= 4096
        payload += data
    with Image.open(BytesIO(b64decode(payload, validate=True))) as thumbnail:
        assert thumbnail.format == "PNG"
        assert thumbnail.size == size
        thumbnail.load()


def test_fit_accounts_for_tall_terminal_cells() -> None:
    area = Region(10, 5, 40, 20)
    assert image_preview._fit(area, Size(800, 400), 0.5) == Region(10, 10, 40, 10)
    assert image_preview._fit(area, Size(400, 800), 0.5) == Region(20, 5, 20, 20)


@pytest.mark.asyncio
async def test_preview_reuses_pixels_and_frees_only_its_own_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "image.png"
    Image.new("RGB", (120, 80)).save(source)
    text = tmp_path / "notes.txt"
    text.write_text("hello")
    app = GhostwriterApp()
    writes: list[str] = []
    monkeypatch.setattr(image_preview, "supports_kitty", lambda app: True)
    async with app.run_test(size=(140, 40)) as pilot:
        monkeypatch.setattr(app._driver, "write", writes.append)
        app._add_paths([source, text])
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        panel = app.query_one("#preview-message")
        assert panel._placement in panel.content_region
        assert len(writes) == 1
        image_id = panel._image_id
        assert f"a=t,f=100,i={image_id}," in writes[0]
        assert f"a=p,i={image_id}," in writes[0]
        assert "C=1,q=2" in writes[0]
        writes.clear()
        await pilot.press("a", "b", "c")
        assert not writes

        await pilot.press("f1")
        assert f"a=d,d=i,i={image_id}," in writes[-1]
        await pilot.press("escape")
        assert f"a=p,i={image_id}," in writes[-1]
        before = panel._placement
        await pilot.resize_terminal(170, 48)
        await pilot.pause()
        assert panel._placement != before
        before = panel._placement
        await pilot.mouse_down("#width-handle")
        await pilot.hover("#workspace", offset=(90, 10))
        await pilot.mouse_up("#width-handle")
        await pilot.pause()
        assert panel._placement != before
        assert panel._placement in panel.content_region
        assert not any("a=t" in write for write in writes)

        table = app.query_one("#attachments")
        table.focus()
        await pilot.press("down")
        await pilot.pause()
        assert writes[-1] == f"\x1b_Ga=d,d=I,i={image_id},q=2\x1b\\"
        assert app.query_one("#text-preview").text == "hello"


@pytest.mark.asyncio
async def test_stale_decode_is_discarded_and_bad_image_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = tmp_path / "first.png"
    Image.new("RGB", (20, 20)).save(first)
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    started, release = Event(), Event()
    decode = image_preview._thumbnail

    def slow_decode(path: Path, image_id: int, bounds: Size) -> tuple[Size, str]:
        if path == first:
            started.set()
            release.wait(5)
        return decode(path, image_id, bounds)

    monkeypatch.setattr(image_preview, "_thumbnail", slow_decode)
    monkeypatch.setattr(image_preview, "supports_kitty", lambda app: True)
    app = GhostwriterApp()
    writes: list[str] = []
    async with app.run_test(size=(140, 40)) as pilot:
        monkeypatch.setattr(app._driver, "write", writes.append)
        app._add_paths([first, broken])
        try:
            assert await asyncio.to_thread(started.wait, 3)
            app.query_one("#attachments").move_cursor(row=1)
            await pilot.pause()
        finally:
            release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.query_one("#preview-message").render().plain == "Image preview unavailable"
        assert writes == []
