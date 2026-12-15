from __future__ import annotations

import asyncio
import base64
import logging
import re
import time
import unicodedata

from deskpilot_core.config import DeskPilotConfig, default_data_dir
from deskpilot_core.models import (
    _BROWSER_APP_NAMES,
    BBox,
    PerceptionMode,
    PerceptionResult,
    PerceptionTimings,
    ScreenDiff,
    UIElement,
    WindowContext,
    is_browser_tab_element,
)
from deskpilot_core.ports import PlatformAdapter, VLMProvider
from deskpilot_core.safety import SafetyEngine

logger = logging.getLogger("deskpilot.perception")

_UI_FILLER_TOKENS: frozenset[str] = frozenset(
    {
        # English conversational / UI filler
        "the",
        "a",
        "an",
        "on",
        "in",
        "at",
        "to",
        "of",
        "for",
        "with",
        "video",
        "button",
        "link",
        "icon",
        "tab",
        "tabs",
        "page",
        "window",
        "click",
        "press",
        "tap",
        "open",
        "play",
        # Greek conversational / UI filler (accent-stripped, final sigma normalized)
        "το",
        "τη",
        "την",
        "τον",
        "τα",
        "του",
        "τησ",
        "των",
        "στο",
        "στη",
        "στην",
        "στον",
        "στα",
        "σε",
        "ενα",
        "μια",
        "βιντεο",
        "κουμπι",
        "συνδεσμο",
        "εικονιδιο",
        "καρτελα",
        "καρτελεσ",
        "καρτελασ",
        "ταμπ",
        "παραθυρο",
        "σελιδα",
        "πατα",
        "πατησε",
        "ανοιξε",
        "παιξε",
    }
)

_TAB_HINT_TOKENS: frozenset[str] = frozenset(
    {"tab", "tabs", "καρτελα", "καρτελεσ", "καρτελασ", "ταμπ"}
)


_HUD_TEXT_RE = re.compile(
    r"^(?:Tiny\s+Finding:|Finding:|Tiny\s+Click|Click\s*\(\d+|Type\b|Hotkey\b|Scroll\b|Move\b|Ready$|Listening|Thinking|Speaking)",
    re.IGNORECASE,
)


def _strip_hud_text(elements: list[UIElement]) -> list[UIElement]:
    """Drop OCR hits that are DeskPilot's own HUD status pill text."""
    return [el for el in elements if not _HUD_TEXT_RE.match((el.name or "").strip())]


def _normalize_text(text: str) -> str:
    """Lowercase, strip combining accents (Greek/Latin), unify final sigma, and normalize punctuation."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    chars: list[str] = []
    for ch in decomposed:
        if unicodedata.category(ch) == "Mn":
            continue
        if ch == "ς":
            ch = "σ"
        chars.append(ch if ch.isalnum() else " ")
    return " ".join("".join(chars).split())


def _content_token_list(norm_text: str) -> list[str]:
    """Return ordered meaningful tokens, stripping generic UI/voice filler only when specifics remain."""
    raw = [tok for tok in norm_text.split() if tok]
    if not raw:
        return []
    filtered = [tok for tok in raw if tok not in _UI_FILLER_TOKENS]
    return filtered if filtered else raw


def _content_tokens(norm_text: str) -> set[str]:
    """Return meaningful token set, preserving fallback to raw tokens when all tokens are filler."""
    return set(_content_token_list(norm_text))


_PARTIAL_SUBSTRING_SCORE = 0.35


def _whole_word_in(needle: str, haystack: str) -> bool:
    return bool(re.search(rf"(?:^|\s){re.escape(needle)}(?:$|\s)", haystack))


def _fuzzy_score(element: UIElement, query: str) -> float:
    q = _normalize_text(query)
    if not q:
        return 0.0
    name = _normalize_text(element.name)
    role = _normalize_text(element.role)
    combined = f"{role} {name}".strip()
    if not name and not role:
        return 0.0
    if name == q:
        return 1.0
    partial = 0.0
    if name and q in name:
        if _whole_word_in(q, name):
            return 0.90
        partial = _PARTIAL_SUBSTRING_SCORE
    if q in combined:
        if _whole_word_in(q, combined):
            return 0.80
        partial = _PARTIAL_SUBSTRING_SCORE

    q_token_list = _content_token_list(q)
    q_tokens = set(q_token_list)
    c_tokens = _content_tokens(name) or _content_tokens(combined)
    if not q_tokens or not c_tokens:
        return partial
    q_phrase = " ".join(q_token_list)
    if name and q_phrase and name == q_phrase:
        return 0.94
    if name and q_phrase and q_phrase in name:
        if _whole_word_in(q_phrase, name):
            return 0.86
        partial = _PARTIAL_SUBSTRING_SCORE

    overlap = len(q_tokens & c_tokens) / float(len(q_tokens))
    return max(partial, overlap * 0.78 if overlap > 0 else 0.0)


def _score_element(element: UIElement, query: str) -> float:
    score = _fuzzy_score(element, query)
    if score <= 0.0:
        return 0.0
    q_norm = _normalize_text(query)
    if element.role == "TabItem" and any(tok in _TAB_HINT_TOKENS for tok in q_norm.split()):
        score = min(1.12, score + 0.10)
    if element.role == "TextBlock":
        if any(
            kw in q_norm
            for kw in (
                "reply",
                "response",
                "answer",
                "paragraph",
                "message",
                "block",
                "section",
                "απαντηση",
                "παραγραφο",
                "μηνυμα",
                "κειμενο",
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


def _window_capture_bbox(window: WindowContext) -> BBox | None:
    """Return active window bounds when large enough for sharper window-scoped OCR/VLM capture."""
    if (
        window.bbox is not None
        and window.bbox.width > 100
        and window.bbox.height > 100
        and window.app_name.lower() != "explorer.exe"
    ):
        return window.bbox
    return None


def _rank_and_trim_elements(
    tree_elements: list[UIElement],
    ocr_elements: list[UIElement],
    vlm_elements: list[UIElement],
    window: WindowContext,
    limit: int,
    query: str | None,
    include_vlm: bool,
) -> list[UIElement]:
    """Rank matched OCR/VLM/tree elements first so dense UIA trees never truncate query hits."""
    combined = list(tree_elements) + list(ocr_elements) + (list(vlm_elements) if include_vlm else [])
    if len(combined) <= limit and not query:
        return combined

    if query:
        vlm_ids = {el.id for el in vlm_elements} if include_vlm else set()

        def sort_key(item: tuple[int, UIElement]) -> tuple[int, float, int]:
            idx, el = item
            oversized = _is_oversized_container(el, window) and el.source.value == "tree"
            sc = 0.0 if oversized else _score_element(el, query)
            is_vlm = 1 if el.id in vlm_ids else 0
            tier = 2 if sc >= 0.45 else (1 if is_vlm or sc > 0.0 else 0)
            return (-tier, -sc, idx)

        ranked = [el for _, el in sorted(enumerate(combined), key=sort_key)]
        return ranked[:limit]

    # Without a query, reserve budget for VLM & OCR detections so tree elements don't crowd them out.
    tail = (list(vlm_elements) if include_vlm else []) + list(ocr_elements)
    if not tail:
        return tree_elements[:limit]

    reserved_tail = tail[: max(1, min(len(tail), limit // 2))]
    tree_budget = max(0, limit - len(reserved_tail))
    return (tree_elements[:tree_budget] + reserved_tail)[:limit]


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
        self._ocr_cache_title: str = ""
        self._ocr_cache_bbox: BBox | None = None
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
        bbox: BBox | None = None,
    ) -> tuple[list[UIElement], float, bool]:
        if (
            not config.perception.ocr_enabled
            or not self._platform.ocr.available
            or window.is_blacklisted
        ):
            return [], 0.0, False

        now = time.monotonic()
        lang = config.perception.ocr_language or "auto"
        screen_changed = bool(diff and diff.changed and diff.diff_ratio > 0.004)
        if (
            not force
            and not screen_changed
            and self._ocr_cache_elements
            and self._ocr_cache_hwnd == window.hwnd
            and self._ocr_cache_title == window.title
            and self._ocr_cache_bbox == bbox
            and self._ocr_cache_lang == lang
            and (now - self._ocr_cache_ts) <= 3.0
        ):
            return list(self._ocr_cache_elements), 0.1, True

        t0 = time.perf_counter()
        try:
            rgba, w, h, ox, oy, sx, sy = await self._platform.capture.capture_rgba(
                bbox=bbox, max_dim=2560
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
            els = _strip_hud_text(list(els))
            self._ocr_cache_hwnd = window.hwnd
            self._ocr_cache_title = window.title
            self._ocr_cache_bbox = bbox
            self._ocr_cache_ts = time.monotonic()
            self._ocr_cache_lang = lang
            self._ocr_cache_elements = list(els)
            return els, (time.perf_counter() - t0) * 1000.0, False
        except Exception as exc:
            logger.debug("Fast OCR extraction failed: %s", exc)
            return [], (time.perf_counter() - t0) * 1000.0, False

    async def warm_cache(self, config: DeskPilotConfig) -> None:
        """Silently refresh Tier 1 + Tier 1.5 OCR cache on idle settled frames (never calls VLM)."""
        if not config.perception.ocr_enabled or not self._platform.ocr.available:
            return
        try:
            raw_window = await self._platform.accessibility.get_active_window_context()
            window = self._safety.annotate_window(raw_window)
            if window.is_blacklisted:
                return
            await self._get_ocr_elements(
                window, diff=None, config=config, force=True, bbox=_window_capture_bbox(window)
            )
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
            tree_fetch_limit = max(limit, 180) if query else limit
            w, els = await self._platform.accessibility.get_active_window_tree(
                max_elements=tree_fetch_limit,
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

        win_bbox = _window_capture_bbox(window)

        if run_ocr:
            if config.perception.ocr_enabled and self._platform.ocr.available:
                ocr_elements, ocr_ms, from_cache = await self._get_ocr_elements(
                    window, diff, config, bbox=win_bbox
                )
                if query:
                    best_ocr = max((_score_element(el, query) for el in ocr_elements), default=0.0)
                    if best_ocr < 0.55 and from_cache:
                        ocr_elements, fresh_ms, _ = await self._get_ocr_elements(
                            window, diff, config, force=True, bbox=win_bbox
                        )
                        ocr_ms += fresh_ms
                        best_ocr = max(
                            (_score_element(el, query) for el in ocr_elements), default=0.0
                        )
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

        if run_vlm and not config.vlm.enabled and req_mode != PerceptionMode.VISION:
            run_vlm = False
            if not fallback_reason:
                fallback_reason = "Local VLM disabled (using fast OS tree + OCR)"

        screenshot_b64: str | None = None
        img_w = 0
        img_h = 0

        if run_vlm or include_screenshot:
            vlm_dim = min(1600, config.vlm.max_image_dim) if run_vlm else config.vlm.max_image_dim
            cap_bbox = None if include_screenshot else win_bbox
            b64, img_w, img_h, ox, oy, sx, sy = await self._platform.capture.capture_base64(
                bbox=cap_bbox, max_dim=vlm_dim, fmt="JPEG"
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

        if req_mode == PerceptionMode.VISION:
            primary_elements = vlm_elements[:limit]
            mode_used = PerceptionMode.VISION
        elif req_mode == PerceptionMode.COMPARE:
            primary_elements = _rank_and_trim_elements(
                tree_elements=tree_elements,
                ocr_elements=ocr_elements,
                vlm_elements=[],
                window=window,
                limit=limit,
                query=query,
                include_vlm=False,
            )
            mode_used = PerceptionMode.COMPARE
        elif fallback_triggered and vlm_elements:
            primary_elements = _rank_and_trim_elements(
                tree_elements=tree_elements,
                ocr_elements=ocr_elements,
                vlm_elements=vlm_elements,
                window=window,
                limit=limit,
                query=query,
                include_vlm=True,
            )
            mode_used = PerceptionMode.AUTO
        else:
            primary_elements = _rank_and_trim_elements(
                tree_elements=tree_elements,
                ocr_elements=ocr_elements,
                vlm_elements=[],
                window=window,
                limit=limit,
                query=query,
                include_vlm=False,
            )
            mode_used = PerceptionMode.TREE if req_mode != PerceptionMode.AUTO else PerceptionMode.AUTO

        self._cache_elements(primary_elements + vlm_elements)
        total_ms = (time.perf_counter() - t_start) * 1000.0

        result = PerceptionResult(
            window=window,
            elements=primary_elements,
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
        if mode == PerceptionMode.VISION and not res.vlm_elements and not res.window.is_blacklisted:
            limit = config.perception.max_tree_elements
            t_tree = time.perf_counter()
            _, tree_els = await self._platform.accessibility.get_active_window_tree(
                max_elements=max(limit, 180),
                max_depth=config.perception.max_tree_depth,
                timeout_ms=config.perception.tree_timeout_ms,
            )
            rescue_tree_ms = (time.perf_counter() - t_tree) * 1000.0
            tree_non_container = [
                el for el in tree_els if not _is_oversized_container(el, res.window)
            ]
            best_tree = max((_score_element(el, target) for el in tree_non_container), default=0.0)
            ocr_els: list[UIElement] = []
            rescue_ocr_ms = 0.0
            if best_tree < 0.55 and config.perception.ocr_enabled and self._platform.ocr.available:
                win_bbox = _window_capture_bbox(res.window)
                ocr_els, rescue_ocr_ms, from_cache = await self._get_ocr_elements(
                    res.window, diff=None, config=config, bbox=win_bbox
                )
                best_ocr = max((_score_element(el, target) for el in ocr_els), default=0.0)
                if best_ocr < 0.55 and from_cache:
                    ocr_els, fresh_ms, _ = await self._get_ocr_elements(
                        res.window, diff=None, config=config, force=True, bbox=win_bbox
                    )
                    rescue_ocr_ms += fresh_ms

            fast_ranked = _rank_and_trim_elements(
                tree_elements=tree_els,
                ocr_elements=ocr_els,
                vlm_elements=[],
                window=res.window,
                limit=limit,
                query=target,
                include_vlm=False,
            )
            rescue_reason = "VLM returned no matches; fell back to fast OS tree/OCR"
            combined_reason = (
                f"{res.fallback_reason}; {rescue_reason}" if res.fallback_reason else rescue_reason
            )
            res = res.model_copy(
                update={
                    "elements": fast_ranked,
                    "fallback_triggered": True,
                    "fallback_reason": combined_reason,
                    "timings": res.timings.model_copy(
                        update={
                            "tree_ms": round(res.timings.tree_ms + rescue_tree_ms, 2),
                            "ocr_ms": round(res.timings.ocr_ms + rescue_ocr_ms, 2),
                            "total_ms": round(
                                res.timings.total_ms + rescue_tree_ms + rescue_ocr_ms, 2
                            ),
                        }
                    ),
                }
            )
            self._cache_elements(fast_ranked)
            self._last_result = res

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

    def rank_candidates(
        self, result: PerceptionResult, target: str, limit: int = 6
    ) -> list[tuple[float, UIElement]]:
        """Return top (score, element) pairs across tree/OCR and VLM elements, deduplicated by id."""
        vlm_ids = {el.id for el in result.vlm_elements}
        seen: set[str] = set()
        scored: list[tuple[float, UIElement]] = []
        for el in list(result.elements) + list(result.vlm_elements):
            if el.id in seen:
                continue
            seen.add(el.id)
            if el.source.value not in ("vlm", "ocr") and _is_oversized_container(el, result.window):
                continue
            sc = _score_element(el, target)
            if result.fallback_triggered and el.id in vlm_ids:
                sc = max(sc, 0.5)
            scored.append((sc, el))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[: max(0, limit)]

    def _save_latest_screenshot(self, image_b64: str, ext: str = "jpg") -> str | None:
        try:
            out_dir = default_data_dir()
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / f"latest_screen.{ext}"
            out_path.write_bytes(base64.b64decode(image_b64))
            return str(out_path)
        except Exception:
            return None

    async def _fallback_screen_summary(
        self,
        config: DeskPilotConfig,
        window: WindowContext,
        image_b64: str,
        bbox: BBox | None,
        ext: str,
        reason: str,
    ) -> str:
        shot_path = self._save_latest_screenshot(image_b64, ext=ext)
        lines: list[str] = []
        if config.perception.ocr_enabled and self._platform.ocr.available:
            try:
                rgba, w, h, ox, oy, sx, sy = await self._platform.capture.capture_rgba(
                    bbox=bbox, max_dim=1920
                )
                ocr_els = await self._platform.ocr.extract_elements(
                    rgba_bytes=rgba,
                    width=w,
                    height=h,
                    origin_x=ox,
                    origin_y=oy,
                    scale_x=sx,
                    scale_y=sy,
                    language=config.perception.ocr_language or "auto",
                )
                lines.extend(
                    f"[OCR] {el.name}" for el in ocr_els[:30] if el.name.strip()
                )
            except Exception:
                pass
        if not lines:
            try:
                _, tree_els = await self._platform.accessibility.get_active_window_tree(
                    max_elements=30,
                    max_depth=min(6, config.perception.max_tree_depth),
                    timeout_ms=config.perception.tree_timeout_ms,
                )
                lines.extend(
                    f"[{el.role}] {el.name}" for el in tree_els[:25] if el.name.strip()
                )
            except Exception:
                pass

        header = f"Active window: {window.title or 'Unknown'} ({window.app_name or 'unknown'}) — {reason}."
        body = "Visible text/UI: " + (" | ".join(lines) if lines else "(no readable text extracted)")
        footer = f" [Screenshot saved at: {shot_path}]" if shot_path else ""
        return f"{header}\n{body}{footer}"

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
        if config.vlm.enabled:
            try:
                answer = await self._vlm.describe_region(config=config.vlm, image_b64=b64, prompt=prompt)
                return answer, window
            except Exception as exc:
                reason = f"Local VLM unreachable ({exc}); used OCR/Tree fallback"
        else:
            reason = "Local VLM disabled; used OCR/Tree fallback"
        summary = await self._fallback_screen_summary(config, window, b64, bbox, "png", reason)
        return summary, window

    async def _get_visible_browser_tabs(
        self, window: WindowContext, config: DeskPilotConfig
    ) -> list[str]:
        """Collect unique visible browser tab titles without descending into page ARIA tabs."""
        if window.is_blacklisted or window.app_name.lower() not in _BROWSER_APP_NAMES:
            return []
        try:
            _, tree_els = await self._platform.accessibility.get_active_window_tree(
                max_elements=80,
                max_depth=6,
                timeout_ms=min(500, config.perception.tree_timeout_ms),
            )
        except Exception:
            return []

        tabs: list[str] = []
        seen: set[str] = set()
        for el in tree_els:
            if not is_browser_tab_element(el, window):
                continue
            tab_name = el.name.strip()[:60]
            if tab_name and tab_name not in seen:
                seen.add(tab_name)
                tabs.append(tab_name)
        return tabs

    async def describe_screen(
        self, config: DeskPilotConfig, prompt: str
    ) -> tuple[str, WindowContext, list[str]]:
        raw_window = await self._platform.accessibility.get_active_window_context()
        window = self._safety.annotate_window(raw_window)
        if window.is_blacklisted:
            return f"Blocked: {window.blacklist_reason}", window, []
        capture_bbox = window.bbox if (window.bbox and window.bbox.width > 100 and window.bbox.height > 100) else None
        b64, *_ = await self._platform.capture.capture_base64(
            bbox=capture_bbox, max_dim=min(1600, config.vlm.max_image_dim), fmt="JPEG"
        )
        answer: str | None = None
        browser_tabs: list[str] = []
        fallback_reason: str | None = None

        if config.vlm.enabled:
            vlm_res, browser_tabs = await asyncio.gather(
                self._vlm.describe_region(config=config.vlm, image_b64=b64, prompt=prompt),
                self._get_visible_browser_tabs(window, config),
                return_exceptions=True,
            )
            if isinstance(browser_tabs, BaseException):
                browser_tabs = []
            if isinstance(vlm_res, BaseException):
                fallback_reason = f"Local VLM unreachable ({vlm_res}); used OCR/Tree fallback"
            else:
                answer = vlm_res
        else:
            fallback_reason = "Local VLM disabled; used OCR/Tree fallback"
            browser_tabs = await self._get_visible_browser_tabs(window, config)

        if answer is None:
            answer = await self._fallback_screen_summary(
                config, window, b64, capture_bbox, "jpg", fallback_reason or "Used OCR/Tree fallback"
            )

        if browser_tabs:
            answer = (
                f"{answer}\n\nOpen visible browser tabs ({len(browser_tabs)}): "
                + " | ".join(browser_tabs)
            )
        return answer, window, browser_tabs
