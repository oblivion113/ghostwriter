"""Place one local thumbnail over Textual's preview panel using Kitty graphics."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from secrets import randbelow

from textual import work
from textual.app import App
from textual.geometry import Region, Size
from textual.widgets import Static


def supports_kitty(app: App) -> bool:
    term = os.getenv("TERM", "").lower()
    if app.is_headless or app.is_inline or os.getenv("TMUX") or term.startswith(("tmux", "screen")):
        return False
    override = os.getenv("GHOSTWRITER_IMAGE_PROTOCOL")
    if override:
        return override.lower() == "kitty"
    return (
        os.getenv("TERM_PROGRAM", "").lower() in {"rex", "ghostty", "kitty"}
        or term in {"xterm-kitty", "xterm-ghostty"}
        or bool(os.getenv("KITTY_WINDOW_ID") or os.getenv("GHOSTTY_RESOURCES_DIR"))
    )


def _cell_size() -> Size:
    # Read the terminal size without competing with Textual's input thread for replies.
    try:
        import fcntl
        import struct
        import termios

        rows, cols, width, height = struct.unpack(
            "4H", fcntl.ioctl(2, termios.TIOCGWINSZ, bytes(8))
        )
        if rows and cols and width and height:
            return Size(max(1, round(width / cols)), max(1, round(height / rows)))
    except (ImportError, OSError):
        pass
    return Size(9, 18)


def _thumbnail(source: Path, image_id: int, bounds: Size) -> tuple[Size, str]:
    from base64 import b64encode
    from io import BytesIO

    from PIL import Image, ImageOps

    if not source.is_file() or source.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Unsupported image file")
    try:
        image = Image.open(source, formats=("PNG", "JPEG", "GIF", "WEBP", "BMP"))
    except Image.DecompressionBombError as error:
        raise ValueError("Image too large") from error
    with image:
        if image.width * image.height > 25_000_000:
            raise ValueError("Image too large")
        image.thumbnail(bounds)
        mode = "RGBA" if image.has_transparency_data else "RGB"
        thumbnail = ImageOps.exif_transpose(image).convert(mode)
        thumbnail.info.clear()
        png = BytesIO()
        thumbnail.save(png, format="PNG", compress_level=1)

    data = b64encode(png.getbuffer()).decode("ascii")
    chunks = []
    for start in range(0, len(data), 4096):
        header = f"a=t,f=100,i={image_id}," if start == 0 else ""
        more = int(start + 4096 < len(data))
        chunks.append(f"\x1b_G{header}q=2,m={more};{data[start : start + 4096]}\x1b\\")
    return Size(*thumbnail.size), "".join(chunks)


def _fit(area: Region, pixels: Size, aspect: float) -> Region:
    ratio = pixels.width / pixels.height / aspect
    width = max(1, min(area.width, round(area.height * ratio)))
    height = max(1, min(area.height, round(area.width / ratio)))
    x = area.x + (area.width - width) // 2
    y = area.y + (area.height - height) // 2
    return Region(x, y, width, height)


class PreviewPanel(Static):
    _source: Path | None = None
    _loading = False
    _thumbnail: tuple[Size, str] | None = None
    _uploaded = False
    _placement: Region | None = None
    _cell = Size(9, 18)

    def on_resize(self) -> None:
        if self._source is not None:
            self._cell = _cell_size()

    def on_mount(self) -> None:
        self.app.app_resume_signal.subscribe(self, self._resume)

    def _resume(self, app: App) -> None:
        self._uploaded = False
        self._placement = None
        self.refresh()

    def clear_image(self) -> None:
        self._source = None
        self._thumbnail = None
        if self._uploaded:
            self.app._driver.write(f"\x1b_Ga=d,d=I,i={self._image_id},q=2\x1b\\")
            self._placement = None
            self._uploaded = False

    def show_image(self, source: Path) -> None:
        if source == self._source:
            return
        self.clear_image()
        if not supports_kitty(self.app):
            self.update("Image preview not supported")
            return
        self.update("Loading image…")
        self._source = source
        self._cell = _cell_size()
        self._image_id = randbelow(0x7FFFFFFF) + 1
        if not self._loading:
            self._loading = True
            self._load_image()

    @work
    async def _load_image(self) -> None:
        # A cancelled asyncio task can't stop a running decoder. Keep just one in flight.
        try:
            while self._source is not None:
                await asyncio.sleep(0.05)
                source = self._source
                if source is None:
                    return
                image_id = self._image_id
                # Allow some headroom for resizing without retransmitting the image.
                bounds = Size(
                    min(1024, max(384, self.content_size.width * self._cell.width * 3 // 2)),
                    min(1024, max(384, self.content_size.height * self._cell.height * 3 // 2)),
                )
                try:
                    thumbnail = await asyncio.to_thread(_thumbnail, source, image_id, bounds)
                except (ImportError, OSError, ValueError, SyntaxError, EOFError, RuntimeError):
                    thumbnail = None
                if image_id == self._image_id and self._source is not None:
                    self._thumbnail = thumbnail
                    self.update("" if thumbnail else "Image preview unavailable")
                    return
        finally:
            self._loading = False

    def _visible_placement(self, pixels: Size) -> Region | None:
        if not self.display or self.app.screen is not self.screen:
            return None
        # Textual orders visible widgets front to back. Don't cover tooltips or toasts.
        widgets = self.screen._compositor.visible_widgets
        if self not in widgets:
            return None
        _, clip = widgets[self]
        area = self.content_region.intersection(clip)
        if not area:
            return None
        target = _fit(area, pixels, self._cell.width / self._cell.height)
        for widget, (region, clip) in widgets.items():
            if widget is self:
                return target
            if region.overlaps(target) and clip.overlaps(target):
                return None
        return None

    def sync_image(self) -> None:
        if self._thumbnail is None:
            return
        pixels, upload = self._thumbnail
        target = self._visible_placement(pixels)
        if target == self._placement:
            return
        commands = ""
        if self._placement is not None:
            # Lowercase i removes only the placement, keeping the pixels for reuse.
            commands = f"\x1b_Ga=d,d=i,i={self._image_id},q=2\x1b\\"
        if target is not None:
            if not self._uploaded:
                commands += upload
                self._uploaded = True
            x, y, cols, rows = target
            commands += (
                f"\x1b7\x1b[{y + 1};{x + 1}H"
                f"\x1b_Ga=p,i={self._image_id},c={cols},r={rows},C=1,q=2\x1b\\\x1b8"
            )
        self.app._driver.write(commands)
        self._placement = target
