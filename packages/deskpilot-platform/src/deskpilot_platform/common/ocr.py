from __future__ import annotations

import asyncio
from io import BytesIO
import logging
import shutil
import subprocess
import sys

from PIL import Image

from deskpilot_core.models import BBox, ElementSource, UIElement

logger = logging.getLogger("deskpilot.ocr")

_BCP47_TO_TESS: dict[str, str] = {
    "el": "ell",
    "en": "eng",
    "en-us": "eng",
    "en-gb": "eng",
    "de": "deu",
    "de-de": "deu",
    "fr": "fra",
    "fr-fr": "fra",
    "es": "spa",
    "es-es": "spa",
    "it": "ita",
    "it-it": "ita",
    "pt": "por",
    "pt-br": "por",
    "ru": "rus",
    "ru-ru": "rus",
    "ja": "jpn",
    "ja-jp": "jpn",
    "zh": "chi_sim",
    "zh-cn": "chi_sim",
    "zh-hans": "chi_sim",
    "zh-hant": "chi_tra",
    "ko": "kor",
    "ko-kr": "kor",
}


class NoopOCRProvider:
    """Fallback OCR provider used when native OCR is unavailable or disabled."""

    @property
    def engine_name(self) -> str:
        return "none"

    @property
    def available(self) -> bool:
        return False

    def available_languages(self) -> list[str]:
        return []

    def refresh_languages(self) -> list[str]:
        return []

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
        return []


def _horiz_overlap(a: BBox, b: BBox) -> int:
    return max(0, min(a.x2, b.x2) - max(a.x, b.x))


def cluster_ocr_lines_into_blocks(lines: list[UIElement]) -> list[UIElement]:
    """Group adjacent aligned OCR lines into multi-line paragraph/reply TextBlocks."""
    if len(lines) < 2:
        return []

    ordered = sorted(lines, key=lambda el: (el.bbox.y, el.bbox.x))
    clusters: list[list[UIElement]] = []

    for line in ordered:
        best_idx = -1
        best_dist = 10**9
        for idx, cluster in enumerate(clusters):
            last = cluster[-1]
            cur_bottom = max(c.bbox.y2 for c in cluster)
            gap = line.bbox.y - cur_bottom
            avg_h = sum(c.bbox.height for c in cluster) / float(len(cluster))
            max_gap = max(26.0, avg_h * 1.55)
            # Allow slight upward overlap on same column, reject far away lines.
            if gap < -max(8.0, avg_h * 0.45) or gap > max_gap:
                continue

            block_left = min(c.bbox.x for c in cluster)
            block_right = max(c.bbox.x2 for c in cluster)
            block_box = BBox(
                x=block_left,
                y=cluster[0].bbox.y,
                width=max(1, block_right - block_left),
                height=max(1, cur_bottom - cluster[0].bbox.y),
            )
            overlap = _horiz_overlap(block_box, line.bbox)
            min_w = max(1, min(block_box.width, line.bbox.width))
            aligned_left = abs(line.bbox.x - block_left) <= 75
            # Guard against merging separate side-by-side columns with huge gap.
            if (aligned_left or overlap >= 0.25 * min_w) and abs(gap) < best_dist:
                if abs(line.bbox.x - last.bbox.x2) < 120 or overlap > 0 or aligned_left:
                    best_dist = abs(gap)
                    best_idx = idx

        if best_idx >= 0:
            clusters[best_idx].append(line)
        else:
            clusters.append([line])

    blocks: list[UIElement] = []
    for idx, cluster in enumerate(clusters, start=1):
        if len(cluster) < 2:
            continue
        x1 = min(el.bbox.x for el in cluster)
        y1 = min(el.bbox.y for el in cluster)
        x2 = max(el.bbox.x2 for el in cluster)
        y2 = max(el.bbox.y2 for el in cluster)
        joined = " ".join(el.name.strip() for el in cluster if el.name.strip())
        if len(joined) > 240:
            joined = joined[:237] + "..."
        blocks.append(
            UIElement(
                id=f"ob{idx}",
                role="TextBlock",
                name=joined,
                bbox=BBox(x=x1, y=y1, width=max(8, x2 - x1), height=max(8, y2 - y1)),
                source=ElementSource.OCR,
                interactive=False,
                confidence=0.93,
            )
        )
    return blocks


def parse_tesseract_tsv(
    tsv_text: str,
    origin_x: int = 0,
    origin_y: int = 0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
) -> list[UIElement]:
    """Parse Tesseract `--psm 11 tsv` output into OCR line UIElements plus paragraph TextBlocks."""
    grouped: dict[tuple[str, str, str, str], list[tuple[int, int, int, int, str, float]]] = {}
    lines_raw = tsv_text.splitlines()
    if len(lines_raw) < 2:
        return []

    for row in lines_raw[1:]:
        cols = row.split("\t")
        if len(cols) < 12:
            continue
        word = cols[11].strip()
        if not word:
            continue
        try:
            conf = float(cols[10])
            left = int(cols[6])
            top = int(cols[7])
            width = int(cols[8])
            height = int(cols[9])
        except ValueError:
            continue
        if conf < 20.0 or width <= 0 or height <= 0:
            continue
        key = (cols[1], cols[2], cols[3], cols[4])
        grouped.setdefault(key, []).append((left, top, left + width, top + height, word, conf))

    line_elements: list[UIElement] = []
    for idx, words in enumerate(grouped.values(), start=1):
        words.sort(key=lambda w: w[0])
        lx1 = min(w[0] for w in words)
        ty1 = min(w[1] for w in words)
        rx2 = max(w[2] for w in words)
        by2 = max(w[3] for w in words)
        text = " ".join(w[4] for w in words).strip()
        if not text:
            continue
        avg_conf = sum(w[5] for w in words) / (100.0 * len(words))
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
                confidence=round(min(0.99, max(0.5, avg_conf)), 3),
            )
        )

    blocks = cluster_ocr_lines_into_blocks(line_elements)
    return line_elements + blocks


class TesseractOCRProvider:
    """Cross-platform local OCR via system `tesseract` CLI (supports 100+ languages)."""

    def __init__(self) -> None:
        self._langs_cache: list[str] | None = None

    @property
    def engine_name(self) -> str:
        return "tesseract"

    @property
    def available(self) -> bool:
        return shutil.which("tesseract") is not None

    def available_languages(self) -> list[str]:
        if self._langs_cache is not None:
            return list(self._langs_cache)
        if not self.available:
            self._langs_cache = []
            return []
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            proc = subprocess.run(
                ["tesseract", "--list-langs"],
                capture_output=True,
                text=True,
                timeout=3.0,
                creationflags=creationflags,
            )
            langs = [
                line.strip()
                for line in proc.stdout.splitlines()[1:]
                if line.strip() and line.strip().lower() != "osd"
            ]
            self._langs_cache = sorted(set(langs))
        except Exception:
            self._langs_cache = []
        return list(self._langs_cache)

    def refresh_languages(self) -> list[str]:
        self._langs_cache = None
        return self.available_languages()

    def _resolve_language(self, language: str) -> str:
        installed = self.available_languages()
        raw = (language or "auto").strip()
        if raw.lower() == "auto" or not raw:
            if not installed:
                return "eng"
            picked: list[str] = []
            if "eng" in installed:
                picked.append("eng")
            for code in installed:
                if code != "eng" and len(picked) < 3:
                    picked.append(code)
            return "+".join(picked) if picked else "eng"

        parts = [p.strip() for p in raw.replace(",", "+").split("+") if p.strip()]
        mapped: list[str] = []
        for p in parts:
            low = p.lower()
            tess_code = _BCP47_TO_TESS.get(low) or _BCP47_TO_TESS.get(low.split("-")[0]) or p
            if not installed or tess_code in installed:
                mapped.append(tess_code)
        return "+".join(dict.fromkeys(mapped)) if mapped else (installed[0] if installed else "eng")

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
        img = Image.frombytes("RGBA", (width, height), rgba_bytes, "raw", "RGBA")
        buf = BytesIO()
        img.save(buf, format="PNG", compress_level=1)
        lang_expr = self._resolve_language(language)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", lang_expr, "--psm", "11", "tsv"],
            input=buf.getvalue(),
            capture_output=True,
            timeout=5.0,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            return []
        tsv = proc.stdout.decode("utf-8", errors="ignore")
        return parse_tesseract_tsv(
            tsv,
            origin_x=origin_x,
            origin_y=origin_y,
            scale_x=scale_x,
            scale_y=scale_y,
        )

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
            logger.debug("Tesseract OCR failed: %s", exc)
            return []
