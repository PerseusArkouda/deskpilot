from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import time
from typing import Any

from deskpilot_core.models import ActionVerification, BBox
from deskpilot_core.ports import PlatformAdapter


@dataclass
class PreActionSnapshot:
    window_title: str
    region_bbox: BBox | None
    region_bytes: bytes | None
    pre_elements: set[tuple[str, str, str]] = field(default_factory=set)
    x: int | None = None
    y: int | None = None


class ActionVerifier:
    """Captures pre/post screen & window state to verify UI actions took effect."""

    def __init__(self, platform: PlatformAdapter) -> None:
        self._platform = platform

    async def capture_pre(self, x: int | None, y: int | None) -> PreActionSnapshot:
        win = await self._platform.accessibility.get_active_window_context()
        # Prime rolling frame diff baseline
        await self._platform.capture.compute_diff()
        region_bbox: BBox | None = None
        region_bytes: bytes | None = None
        if x is not None and y is not None:
            region_bbox = BBox(x=max(0, x - 64), y=max(0, y - 64), width=128, height=128)
            _, region_bytes = await self._platform.capture.compute_region_diff(region_bbox, None)
        pre_elements: set[tuple[str, str, str]] = set()
        try:
            _, tree_els = await self._platform.accessibility.get_active_window_tree(
                max_elements=60, max_depth=8, timeout_ms=250
            )
            pre_elements = {(el.role, el.name, el.value) for el in tree_els}
        except Exception:
            pass
        return PreActionSnapshot(
            window_title=win.title,
            region_bbox=region_bbox,
            region_bytes=region_bytes,
            pre_elements=pre_elements,
            x=x,
            y=y,
        )

    async def _ocr_popup_fallback(self, x: int, y: int, diff: Any) -> list[dict[str, Any]]:
        """OCR a ~650px crop around the action point to expose GPU-rendered popup items."""
        try:
            if not self._platform.ocr.available:
                return []
            size = 650
            sw = int(getattr(diff, "screen_width", 0) or 0)
            sh = int(getattr(diff, "screen_height", 0) or 0)
            left = max(0, x - size // 2)
            top = max(0, y - size // 2)
            if sw > 0:
                left = max(0, min(left, sw - size))
            if sh > 0:
                top = max(0, min(top, sh - size))
            w = min(size, sw) if sw > 0 else size
            h = min(size, sh) if sh > 0 else size
            bbox = BBox(x=left, y=top, width=w, height=h)
            rgba, cw, ch, ox, oy, sx, sy = await self._platform.capture.capture_rgba(
                bbox=bbox, max_dim=1280
            )
            els = await self._platform.ocr.extract_elements(
                rgba_bytes=rgba,
                width=cw,
                height=ch,
                origin_x=ox,
                origin_y=oy,
                scale_x=sx,
                scale_y=sy,
                language="auto",
            )
        except Exception:
            return []
        out: list[dict[str, Any]] = []
        for el in els:
            name = (el.name or "").strip()
            if len(name) < 2:
                continue
            out.append(
                {
                    "id": el.id,
                    "role": "MenuItem",
                    "name": name,
                    "value": "",
                    "center": [el.bbox.cx, el.bbox.cy],
                }
            )
            if len(out) >= 8:
                break
        return out

    async def verify_post(
        self, pre: PreActionSnapshot, settle_ms: int = 140
    ) -> ActionVerification:
        t0 = time.perf_counter()
        if settle_ms > 0:
            await asyncio.sleep(settle_ms / 1000.0)

        post_win = await self._platform.accessibility.get_active_window_context()
        diff = await self._platform.capture.compute_diff()

        region_ratio = 0.0
        if pre.region_bbox is not None and pre.region_bytes is not None:
            region_ratio, _ = await self._platform.capture.compute_region_diff(
                pre.region_bbox, pre.region_bytes
            )

        revealed_controls: list[dict[str, Any]] = []

        async def _collect_revealed() -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            try:
                _, post_els = await self._platform.accessibility.get_active_window_tree(
                    max_elements=60, max_depth=8, timeout_ms=250
                )
                for el in post_els:
                    if not (el.interactive or el.name.strip()):
                        continue
                    if (el.role, el.name, el.value) not in pre.pre_elements:
                        found.append(
                            {
                                "id": el.id,
                                "role": el.role,
                                "name": el.name,
                                "value": el.value,
                                "center": [el.bbox.cx, el.bbox.cy],
                            }
                        )
                        if len(found) >= 8:
                            break
            except Exception:
                pass
            return found

        revealed_controls = await _collect_revealed()
        if not revealed_controls and (region_ratio >= 0.06 or diff.diff_ratio >= 0.03):
            # Popups/dropdowns may populate their accessibility tree slightly after painting.
            await asyncio.sleep(0.12)
            revealed_controls = await _collect_revealed()

        if not revealed_controls and post_win.title == pre.window_title and diff.diff_ratio < 0.25:
            if pre.x is not None and pre.y is not None and region_ratio >= 0.08:
                revealed_controls = await self._ocr_popup_fallback(pre.x, pre.y, diff)
            elif pre.x is None and pre.region_bytes == b"type" and diff.diff_ratio >= 0.03:
                wb = post_win.bbox
                revealed_controls = await self._ocr_popup_fallback(max(0, wb.x + 560), max(0, wb.y + 380), diff)

        win_changed = post_win.title != pre.window_title
        changed = bool(diff.changed or region_ratio > 0.005 or win_changed or revealed_controls)
        verify_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ActionVerification(
            verified=changed,
            changed=changed,
            diff_ratio=diff.diff_ratio,
            region_diff_ratio=region_ratio,
            active_window_changed=win_changed,
            pre_window_title=pre.window_title,
            post_window_title=post_win.title,
            verify_ms=verify_ms,
            revealed_controls=revealed_controls,
        )
