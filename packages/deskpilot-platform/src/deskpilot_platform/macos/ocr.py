from __future__ import annotations

import asyncio
import logging
import sys

from deskpilot_core.models import BBox, ElementSource, UIElement
from deskpilot_core.ports import OCRProvider
from deskpilot_platform.common.ocr import (
    NoopOCRProvider,
    TesseractOCRProvider,
    cluster_ocr_lines_into_blocks,
)

logger = logging.getLogger("deskpilot.macos.ocr")

_DEFAULT_VISION_LANGS = [
    "en-US",
    "fr-FR",
    "it-IT",
    "de-DE",
    "es-ES",
    "pt-BR",
    "zh-Hans",
    "zh-Hant",
    "ja-JP",
    "ko-KR",
    "ru-RU",
    "uk-UA",
]


class MacVisionOCRProvider:
    """Fast native macOS OCR using Apple's Vision framework (`VNRecognizeTextRequest`)."""

    @property
    def engine_name(self) -> str:
        return "macos_vision"

    @property
    def available(self) -> bool:
        if sys.platform != "darwin":
            return False
        try:
            import Quartz  # noqa: F401
            import Vision  # noqa: F401

            return True
        except Exception:
            return False

    def available_languages(self) -> list[str]:
        if not self.available:
            return []
        try:
            import Vision

            langs, _err = Vision.VNRecognizeTextRequest.supportedRecognitionLanguagesForTextRecognitionLevel_revision_error_(
                1, 3, None
            )
            if langs:
                return [str(x) for x in langs]
        except Exception:
            pass
        return list(_DEFAULT_VISION_LANGS)

    def refresh_languages(self) -> list[str]:
        return self.available_languages()

    def _extract_sync(
        self,
        rgba_bytes: bytes,
        width: int,
        height: int,
        origin_x: int,
        origin_y: int,
        scale_x: float,
        scale_y: float,
        language: str,
    ) -> list[UIElement]:
        import Quartz
        import Vision

        provider = Quartz.CGDataProviderCreateWithData(None, rgba_bytes, len(rgba_bytes), None)
        color_space = Quartz.CGColorSpaceCreateDeviceRGB()
        cg_image = Quartz.CGImageCreate(
            width,
            height,
            8,
            32,
            width * 4,
            color_space,
            Quartz.kCGBitmapByteOrder32Big | Quartz.kCGImageAlphaPremultipliedLast,
            provider,
            None,
            False,
            Quartz.kCGRenderingIntentDefault,
        )
        if cg_image is None:
            return []

        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(1)
        req.setUsesLanguageCorrection_(True)
        lang_clean = (language or "auto").strip()
        if lang_clean.lower() == "auto" or not lang_clean:
            try:
                req.setAutomaticallyDetectsLanguage_(True)
            except Exception:
                pass
        else:
            langs = [p.strip() for p in lang_clean.replace("+", ",").split(",") if p.strip()]
            if langs:
                req.setRecognitionLanguages_(langs)

        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image, None)
        ok, _err = handler.performRequests_error_([req], None)
        if not ok:
            return []

        line_elements: list[UIElement] = []
        for idx, obs in enumerate(req.results() or [], start=1):
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            text = str(cands[0].string() or "").strip()
            if not text:
                continue
            box = obs.boundingBox()
            # Apple Vision uses normalized bottom-left coordinates.
            lx1 = float(box.origin.x) * width
            bw = float(box.size.width) * width
            bh = float(box.size.height) * height
            ty1 = (1.0 - float(box.origin.y) - float(box.size.height)) * height
            sx = int(round(origin_x + lx1 * scale_x))
            sy = int(round(origin_y + ty1 * scale_y))
            sw = max(8, int(round(bw * scale_x)))
            sh = max(8, int(round(bh * scale_y)))
            line_elements.append(
                UIElement(
                    id=f"o{idx}",
                    role="Text",
                    name=text,
                    bbox=BBox(x=sx, y=sy, width=sw, height=sh),
                    source=ElementSource.OCR,
                    interactive=False,
                    confidence=round(float(cands[0].confidence()), 3),
                )
            )

        return line_elements + cluster_ocr_lines_into_blocks(line_elements)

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
        if not self.available or not rgba_bytes or width <= 0 or height <= 0:
            return []
        try:
            return await asyncio.to_thread(
                self._extract_sync,
                rgba_bytes,
                width,
                height,
                origin_x,
                origin_y,
                scale_x,
                scale_y,
                language,
            )
        except Exception as exc:
            logger.debug("macOS Vision OCR failed: %s", exc)
            return []


def create_macos_ocr_provider() -> OCRProvider:
    """Return Apple Vision OCR if available, else Tesseract CLI, else Noop."""
    vision = MacVisionOCRProvider()
    if vision.available:
        return vision
    tess = TesseractOCRProvider()
    if tess.available:
        return tess
    return NoopOCRProvider()
