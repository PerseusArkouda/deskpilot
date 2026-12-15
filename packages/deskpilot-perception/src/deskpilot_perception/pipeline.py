from __future__ import annotations

import asyncio
import logging
import time

from deskpilot_core.config import DeskPilotConfig
from deskpilot_core.models import (
    BBox,
    PerceptionMode,
    PerceptionResult,
    PerceptionTimings,
    ScreenDiff,
    UIElement,
    WindowContext,
)
from deskpilot_core.ports import PlatformAdapter, VLMProvider
from deskpilot_core.safety import SafetyEngine

logger = logging.getLogger("deskpilot.perception")


def _fuzzy_score(element: UIElement, query: str) -> float:
    q = query.strip().lower()
    if not q:
        return 0.0
    name = element.name.lower()
    role = element.role.lower()
    combined = f"{role} {name}".strip()
    if name == q:
        return 1.0
    if q in name:
        return 0.88
    if q in combined:
        return 0.78
    q_tokens = set(q.split())
    c_tokens = set(combined.split())
    if not q_tokens or not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / float(len(q_tokens))
    return overlap * 0.7 if overlap > 0 else 0.0


def _score_element(element: UIElement, query: str) -> float:
    score = _fuzzy_score(element, query)
    if score <= 0.0:
        return 0.0
    if element.role == "TextBlock":
        q_lower = query.lower()
        if any(
            kw in q_lower
            for kw in (
                "reply",
                "response",
                "answer",
                "paragraph",
                "message",
                "block",
                "section",
                "απάντηση",
                "παράγραφο",
                "μήνυμα",
                "κείμενο",
            )
        ):
            return min(1.15, score + 0.15)
    return score


def _is_oversized_container(element: UIElement, window: WindowContext) -> bool:
    """Detect Electron/Chromium root container elements that span almost the entire window."""
    if window.bbox is None or window.bbox.width <= 0 or window.bbox.height <= 0:
        return False
    return (
        element.bbox.width >= window.bbox.width * 0.85
        and element.bbox.height >= window.bbox.height * 0.70
    )


def _content_area_empty(window: WindowContext, elements: list[UIElement]) -> bool:
    """Detect when a dense UIA tree only covers a top toolbar/ribbon and leaves the main viewport empty."""
    if window.bbox is None or window.bbox.height < 500 or len(elements) < 12:
        return False
    content_top = window.bbox.y + 185
    content_bottom = window.bbox.y2 - 50
    if content_bottom <= content_top:
        return False
    in_content = 0
    for el in elements:
        if not el.name or el.role in ("Pane", "Window", "ScrollBar"):
            continue
        if content_top <= el.bbox.cy <= content_bottom:
            in_content += 1
            if in_content >= 2:
                return False
    return True


class HybridPerceptionEngine:
    """Three-tier perception pipeline: deterministic OS tree + fast local OCR, with VLM fallback."""

    def __init__(
        self,
        platform: PlatformAdapter,
        vlm: VLMProvider,
        safety: SafetyEngine,
    ) -> None:
        self._platform = platform
        self._vlm = vlm
        self._safety = safety
        self._cached_elements: dict[str, UIElement] = {}
        self._last_result: PerceptionResult | None = None
        self._ocr_cache_hwnd: int = 0
        self._ocr_cache_ts: float = 0.0
        self._ocr_cache_lang: str = ""
        self._ocr_cache_elements: list[UIElement] = []

    def get_cached_element(self, element_id: str) -> UIElement | None:
        return self._cached_elements.get(element_id)

    def _cache_elements(self, elements: list[UIElement]) -> None:
        self._cached_elements = {el.id: el for el in elements}

    async def _get_ocr_elements(
        self,
        window: WindowContext,
        diff: ScreenDiff | None,
        config: DeskPilotConfig,
        force: bool = False,
    ) -> tuple[list[UIElement], float]:
        if (
            not config.perception.ocr_enabled
            or not self._platform.ocr.available
            or window.is_blacklisted
        ):
            return [], 0.0

        now = time.monotonic()
        lang = config.perception.ocr_language or "auto"
        screen_changed = bool(diff and diff.changed and diff.diff_ratio > 0.004)
        if (
            not force
            and not screen_changed
            and self._ocr_cache_elements
            and self._ocr_cache_hwnd == window.hwnd
            and self._ocr_cache_lang == lang
            and (now - self._ocr_cache_ts) <= 3.0
        ):
            return list(self._ocr_cache_elements), 0.1

        t0 = time.perf_counter()
        try:
            rgba, w, h, ox, oy, sx, sy = await self._platform.capture.capture_rgba(
                bbox=None, max_dim=2560
            )
            els = await self._platform.ocr.extract_elements(
                rgba_bytes=rgba,
                width=w,
                height=h,
                origin_x=ox,
                origin_y=oy,
                scale_x=sx,
                scale_y=sy,
                language=lang,
            )
            self._ocr_cache_hwnd = window.hwnd
            self._ocr_cache_ts = time.monotonic()
            self._ocr_cache_lang = lang
            self._ocr_cache_elements = list(els)
            return els, (time.perf_counter() - t0) * 1000.0
        except Exception as exc:
            logger.debug("Fast OCR extraction failed: %s", exc)
            return [], (time.perf_counter() - t0) * 1000.0

    async def warm_cache(self, config: DeskPilotConfig) -> None:
        """Silently refresh Tier 1 + Tier 1.5 OCR cache on idle settled frames (never calls VLM)."""
        if not config.perception.ocr_enabled or not self._platform.ocr.available:
            return
        try:
            raw_window = await self._platform.accessibility.get_active_window_context()
            window = self._safety.annotate_window(raw_window)
            if window.is_blacklisted:
                return
            await self._get_ocr_elements(window, diff=None, config=config, force=True)
        except Exception:
            pass

    async def inspect(
        self,
        config: DeskPilotConfig,
        mode: PerceptionMode | None = None,
        query: str | None = None,
        max_elements: int | None = None,
        include_diff: bool = True,
        include_screenshot: bool = False,
    ) -> PerceptionResult:
        t_start = time.perf_counter()
        req_mode = mode or config.perception.default_mode
        limit = max_elements or config.perception.max_tree_elements

        # Tier 1: Fast path (OS tree + frame diff concurrently) unless pure VISION requested.
        tree_ms = 0.0
        ocr_ms = 0.0
        diff_ms = 0.0
        vlm_ms = 0.0
        tree_elements: list[UIElement] = []
        ocr_elements: list[UIElement] = []
        vlm_elements: list[UIElement] = []
        diff: ScreenDiff | None = None

        async def run_tree() -> tuple[WindowContext, list[UIElement], float]:
            t0 = time.perf_counter()
            if req_mode == PerceptionMode.VISION:
                w = await self._platform.accessibility.get_active_window_context()
                return w, [], (time.perf_counter() - t0) * 1000.0
            w, els = await self._platform.accessibility.get_active_window_tree(
                max_elements=limit,
                max_depth=config.perception.max_tree_depth,
                timeout_ms=config.perception.tree_timeout_ms,
            )
            return w, els, (time.perf_counter() - t0) * 1000.0

        async def run_diff() -> ScreenDiff | None:
            if not include_diff:
                return None
            return await self._platform.capture.compute_diff()

        (raw_window, tree_elements, tree_ms), diff = await asyncio.gather(run_tree(), run_diff())
        if diff is not None:
            diff_ms = diff.compute_ms

        window = self._safety.annotate_window(raw_window)
        if window.is_blacklisted:
            total_ms = (time.perf_counter() - t_start) * 1000.0
            res = PerceptionResult(
                window=window,
                elements=[],
                vlm_elements=[],
                mode_requested=req_mode,
                mode_used=PerceptionMode.TREE,
                fallback_triggered=False,
                fallback_reason="Window is blacklisted; UI tree and screenshot redacted.",
                diff=diff,
                timings=PerceptionTimings(
                    tree_ms=round(tree_ms, 2),
                    ocr_ms=0.0,
                    diff_ms=round(diff_ms, 2),
                    vlm_ms=0.0,
                    total_ms=round(total_ms, 2),
                ),
            )
            self._cache_elements([])
            self._last_result = res
            return res

        # Decide whether Tier 1.5 OCR or Tier 2 VLM grounding is needed.
        run_ocr = False
        run_vlm = False
        fallback_triggered = False
        fallback_reason: str | None = None

        if req_mode == PerceptionMode.VISION:
            run_vlm = True
        elif req_mode == PerceptionMode.COMPARE:
            run_vlm = True
        elif req_mode == PerceptionMode.AUTO:
            if window.class_name in config.perception.fallback_window_classes:
                run_ocr = True
                fallback_triggered = True
                fallback_reason = f"Opaque/canvas window class '{window.class_name}'"
            elif len(tree_elements) < config.perception.min_tree_elements:
                run_ocr = True
                fallback_triggered = True
                fallback_reason = (
                    f"Sparse accessibility tree ({len(tree_elements)} < {config.perception.min_tree_elements})"
                )
            elif _content_area_empty(window, tree_elements):
                run_ocr = True
                fallback_triggered = True
                fallback_reason = "Accessibility tree covers toolbar only; main content area empty"
            elif query and config.perception.fallback_on_query_miss:
                non_container = [
                    el for el in tree_elements if not _is_oversized_container(el, window)
                ]
                best = max((_fuzzy_score(el, query) for el in non_container), default=0.0)
                if best < 0.55:
                    run_ocr = True
                    fallback_triggered = True
                    fallback_reason = f"Query '{query}' not matched in accessibility tree"

        if run_ocr:
            if config.perception.ocr_enabled and self._platform.ocr.available:
                ocr_elements, ocr_ms = await self._get_ocr_elements(window, diff, config)
                if query:
                    best_ocr = max((_score_element(el, query) for el in ocr_elements), default=0.0)
                    if best_ocr >= 0.55:
                        run_vlm = False
                        fallback_reason = "Resolved via fast local OCR"
                    else:
                        run_vlm = True
                elif len(ocr_elements) >= 5:
                    run_vlm = False
                    fallback_reason = "Resolved via fast local OCR"
                else:
                    run_vlm = True
            else:
                run_vlm = True

        screenshot_b64: str | None = None
        img_w = 0
        img_h = 0

        if run_vlm or include_screenshot:
            vlm_dim = min(1024, config.vlm.max_image_dim) if run_vlm else config.vlm.max_image_dim
            b64, img_w, img_h, ox, oy, sx, sy = await self._platform.capture.capture_base64(
                bbox=None, max_dim=vlm_dim, fmt="JPEG"
            )
            if include_screenshot:
                screenshot_b64 = b64
            if run_vlm:
                t_vlm = time.perf_counter()
                try:
                    vlm_elements = await self._vlm.ground_elements(
                        config=config.vlm,
                        image_b64=b64,
                        img_w=img_w,
                        img_h=img_h,
                        origin_x=ox,
                        origin_y=oy,
                        scale_x=sx,
                        scale_y=sy,
                        query=query,
                    )
                except Exception as exc:
                    msg = f"VLM fallback failed: {exc}"
                    logger.warning(msg)
                    fallback_reason = f"{fallback_reason}; {msg}" if fallback_reason else msg
                vlm_ms = (time.perf_counter() - t_vlm) * 1000.0

        fast_elements = tree_elements + ocr_elements
        if req_mode == PerceptionMode.VISION:
            primary_elements = vlm_elements
            mode_used = PerceptionMode.VISION
        elif req_mode == PerceptionMode.COMPARE:
            primary_elements = fast_elements
            mode_used = PerceptionMode.COMPARE
        elif fallback_triggered and vlm_elements:
            primary_elements = fast_elements + vlm_elements
            mode_used = PerceptionMode.AUTO
        else:
            primary_elements = fast_elements
            mode_used = PerceptionMode.TREE if req_mode != PerceptionMode.AUTO else PerceptionMode.AUTO

        self._cache_elements(primary_elements + vlm_elements)
        total_ms = (time.perf_counter() - t_start) * 1000.0

        result = PerceptionResult(
            window=window,
            elements=primary_elements[:limit],
            vlm_elements=vlm_elements,
            mode_requested=req_mode,
            mode_used=mode_used,
            fallback_triggered=fallback_triggered,
            fallback_reason=fallback_reason,
            diff=diff,
            timings=PerceptionTimings(
                tree_ms=round(tree_ms, 2),
                ocr_ms=round(ocr_ms, 2),
                diff_ms=round(diff_ms, 2),
                vlm_ms=round(vlm_ms, 2),
                total_ms=round(total_ms, 2),
            ),
            screenshot_b64=screenshot_b64,
            screenshot_width=img_w,
            screenshot_height=img_h,
        )
        self._last_result = result
        return result

    async def find_element(
        self, config: DeskPilotConfig, target: str, mode: PerceptionMode = PerceptionMode.AUTO
    ) -> tuple[UIElement | None, PerceptionResult]:
        res = await self.inspect(config=config, mode=mode, query=target, include_diff=False)
        raw_candidates = (
            res.elements if mode != PerceptionMode.COMPARE else (res.elements + res.vlm_elements)
        )
        candidates = [
            el
            for el in raw_candidates
            if el.source.value in ("vlm", "ocr") or not _is_oversized_container(el, res.window)
        ]
        if not candidates and not res.vlm_elements:
            return None, res

        vlm_ids = {el.id for el in res.vlm_elements}
        fast_only = [el for el in candidates if el.id not in vlm_ids]
        best_fast_score = max((_score_element(el, target) for el in fast_only), default=0.0)

        if res.fallback_triggered and res.vlm_elements and best_fast_score < 0.55:
            scored_vlm = sorted(
                ((_score_element(el, target), el) for el in res.vlm_elements),
                key=lambda pair: pair[0],
                reverse=True,
            )
            return scored_vlm[0][1], res

        scored = sorted(
            ((_score_element(el, target), el) for el in candidates),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if scored:
            best_score, best_el = scored[0]
            if best_score >= 0.45 or best_el.id in vlm_ids:
                return best_el, res
        if res.vlm_elements:
            return res.vlm_elements[0], res
        return None, res

    async def inspect_region(
        self, config: DeskPilotConfig, bbox: BBox, prompt: str
    ) -> tuple[str, WindowContext]:
        raw_window = await self._platform.accessibility.get_active_window_context()
        window = self._safety.annotate_window(raw_window)
        if window.is_blacklisted:
            return f"Blocked: {window.blacklist_reason}", window
        b64, *_ = await self._platform.capture.capture_base64(
            bbox=bbox, max_dim=config.vlm.max_image_dim, fmt="PNG"
        )
        answer = await self._vlm.describe_region(config=config.vlm, image_b64=b64, prompt=prompt)
        return answer, window

    async def describe_screen(
        self, config: DeskPilotConfig, prompt: str
    ) -> tuple[str, WindowContext]:
        raw_window = await self._platform.accessibility.get_active_window_context()
        window = self._safety.annotate_window(raw_window)
        if window.is_blacklisted:
            return f"Blocked: {window.blacklist_reason}", window
        capture_bbox = window.bbox if (window.bbox and window.bbox.width > 100 and window.bbox.height > 100) else None
        b64, *_ = await self._platform.capture.capture_base64(
            bbox=capture_bbox, max_dim=min(1024, config.vlm.max_image_dim), fmt="JPEG"
        )
        answer = await self._vlm.describe_region(config=config.vlm, image_b64=b64, prompt=prompt)
        return answer, window
