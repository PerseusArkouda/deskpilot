from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time

from deskpilot_core.models import ActionVerification, BBox
from deskpilot_core.ports import PlatformAdapter


@dataclass
class PreActionSnapshot:
    window_title: str
    region_bbox: BBox | None
    region_bytes: bytes | None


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
        return PreActionSnapshot(
            window_title=win.title,
            region_bbox=region_bbox,
            region_bytes=region_bytes,
        )

    async def verify_post(
        self, pre: PreActionSnapshot, settle_ms: int = 120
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

        win_changed = post_win.title != pre.window_title
        changed = bool(diff.changed or region_ratio > 0.005 or win_changed)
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
        )
