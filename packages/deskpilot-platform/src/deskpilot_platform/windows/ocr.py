from __future__ import annotations

import logging
import sys
from typing import Any

from deskpilot_core.models import BBox, ElementSource, UIElement
from deskpilot_core.ports import OCRProvider
from deskpilot_platform.common.ocr import (
    NoopOCRProvider,
    TesseractOCRProvider,
    cluster_ocr_lines_into_blocks,
)

logger = logging.getLogger("deskpilot.windows.ocr")


class WinRTOCRProvider:
    """Fast native Windows OCR (multi-language) using Windows.Media.Ocr."""

    def __init__(self) -> None:
        self._engines: dict[str, Any] = {}
        self._langs_cache: list[str] | None = None
        self._available_cache: bool | None = None

    @property
    def engine_name(self) -> str:
        return "windows_winrt"

    def available_languages(self) -> list[str]:
        if self._langs_cache is not None:
            return list(self._langs_cache)
        if sys.platform != "win32":
            self._langs_cache = []
            return []
        try:
            from winrt.windows.media.ocr import OcrEngine

            self._langs_cache = [str(l.language_tag) for l in OcrEngine.available_recognizer_languages]
        except Exception:
            self._langs_cache = []
        return list(self._langs_cache)

    def refresh_languages(self) -> list[str]:
        self._langs_cache = None
        self._engines.clear()
        self._available_cache = None
        return self.available_languages()

    def _get_engine(self, language: str = "auto"):
        if sys.platform != "win32":
            self._available_cache = False
            return None
        key = (language or "auto").strip().lower() or "auto"
        if key in self._engines:
            return self._engines[key]

        try:
            from winrt.windows.media.ocr import OcrEngine

            langs = list(OcrEngine.available_recognizer_languages)
            eng = None
            if key != "auto":
                primary = key.split("-")[0]
                for lang in langs:
                    tag = str(lang.language_tag).lower()
                    if tag == key:
                        eng = OcrEngine.try_create_from_language(lang)
                        break
                if eng is None:
                    for lang in langs:
                        tag = str(lang.language_tag).lower()
                        if tag == primary or tag.startswith(primary + "-"):
                            eng = OcrEngine.try_create_from_language(lang)
                            break

            if eng is None:
                # Auto: prefer non-English Latin-capable pack (e.g. 'el') because it reads both local + English.
                for lang in langs:
                    if not str(lang.language_tag).lower().startswith("en"):
                        eng = OcrEngine.try_create_from_language(lang)
                        if eng is not None:
                            break
            if eng is None:
                eng = OcrEngine.try_create_from_user_profile_languages()
            if eng is None and langs:
                eng = OcrEngine.try_create_from_language(langs[0])

            if eng is not None:
                self._engines[key] = eng
                self._available_cache = True
            return eng
        except Exception as exc:
            logger.debug("WinRT OCR unavailable: %s", exc)
            self._available_cache = False
            return None

    @property
    def available(self) -> bool:
        if self._available_cache is not None:
            return self._available_cache
        return self._get_engine("auto") is not None

    async def extract_elements(
        self,
        rgba_bytes: bytes,
        width: int,
        height: int,
        origin_x: int = 0,
        origin_y: int = 0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        language: str = "auto",
    ) -> list[UIElement]:
        engine = self._get_engine(language)
        if engine is None or not rgba_bytes or width <= 0 or height <= 0:
            return []

        from winrt.windows.graphics.imaging import (
            BitmapAlphaMode,
            BitmapPixelFormat,
            SoftwareBitmap,
        )
        from winrt.windows.storage.streams import DataWriter

        writer = DataWriter()
        writer.write_bytes(rgba_bytes)
        ibuf = writer.detach_buffer()
        bitmap = SoftwareBitmap(
            BitmapPixelFormat.RGBA8,
            int(width),
            int(height),
            BitmapAlphaMode.PREMULTIPLIED,
        )
        bitmap.copy_from_buffer(ibuf)
        result = await engine.recognize_async(bitmap)

        line_elements: list[UIElement] = []
        for idx, line in enumerate(result.lines, start=1):
            text = (line.text or "").strip()
            if not text:
                continue
            words = list(line.words)
            if not words:
                continue
            rects = [w.bounding_rect for w in words]
            lx1 = min(float(r.x) for r in rects)
            ty1 = min(float(r.y) for r in rects)
            rx2 = max(float(r.x) + float(r.width) for r in rects)
            by2 = max(float(r.y) + float(r.height) for r in rects)
            sx = int(round(origin_x + lx1 * scale_x))
            sy = int(round(origin_y + ty1 * scale_y))
            sw = max(8, int(round((rx2 - lx1) * scale_x)))
            sh = max(8, int(round((by2 - ty1) * scale_y)))
            line_elements.append(
                UIElement(
                    id=f"o{idx}",
                    role="Text",
                    name=text,
                    bbox=BBox(x=sx, y=sy, width=sw, height=sh),
                    source=ElementSource.OCR,
                    interactive=False,
                    confidence=0.95,
                )
            )

        blocks = cluster_ocr_lines_into_blocks(line_elements)
        return line_elements + blocks


def create_windows_ocr_provider() -> OCRProvider:
    """Return WinRT OCR if available, else Tesseract CLI, else Noop."""
    winrt_ocr = WinRTOCRProvider()
    if winrt_ocr.available:
        return winrt_ocr
    tess = TesseractOCRProvider()
    if tess.available:
        return tess
    return NoopOCRProvider()
