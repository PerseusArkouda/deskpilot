from __future__ import annotations

import asyncio
import base64
from io import BytesIO
import time

import mss
import numpy as np
from PIL import Image

from deskpilot_core.models import BBox, ScreenDiff


def _open_mss():
    cls = getattr(mss, "MSS", None) or mss.mss
    return cls()


def _clamp_region(bbox: BBox, monitor: dict[str, int] | None) -> dict[str, int]:
    """Clamp a window bbox inside the virtual monitor so maximized borders (-8,-8) never shift mss grabs."""
    if not monitor or "left" not in monitor or "width" not in monitor:
        return {
            "left": int(bbox.x),
            "top": int(bbox.y),
            "width": max(1, int(bbox.width)),
            "height": max(1, int(bbox.height)),
        }
    mon_l = int(monitor["left"])
    mon_t = int(monitor["top"])
    mon_r = mon_l + max(1, int(monitor["width"]))
    mon_b = mon_t + max(1, int(monitor["height"]))

    x1 = max(mon_l, min(mon_r - 1, int(bbox.x)))
    y1 = max(mon_t, min(mon_b - 1, int(bbox.y)))
    x2 = max(x1 + 1, min(mon_r, int(bbox.x) + max(1, int(bbox.width))))
    y2 = max(y1 + 1, min(mon_b, int(bbox.y) + max(1, int(bbox.height))))
    return {
        "left": x1,
        "top": y1,
        "width": max(1, x2 - x1),
        "height": max(1, y2 - y1),
    }


class MssScreenCapture:
    """Fast cross-platform screen capture & in-memory frame differencing via mss + NumPy."""

    def __init__(self, diff_sample_w: int = 160, diff_sample_h: int = 90, pixel_threshold: int = 16) -> None:
        self._diff_w = diff_sample_w
        self._diff_h = diff_sample_h
        self._pixel_threshold = pixel_threshold
        self._prev_gray: np.ndarray | None = None

    def _grab_virtual_monitor_sync(self) -> tuple[Image.Image, int, int, int, int]:
        # mss holds thread-local GDI/X11 handles; open per-call on the worker thread.
        with _open_mss() as sct:
            mon = sct.monitors[0]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            return img, int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])

    def _compute_diff_sync(self) -> ScreenDiff:
        t0 = time.perf_counter()
        img, origin_x, origin_y, width, height = self._grab_virtual_monitor_sync()
        gray_img = img.convert("L").resize((self._diff_w, self._diff_h), Image.Resampling.BILINEAR)
        curr = np.asarray(gray_img, dtype=np.int16)

        if self._prev_gray is None or self._prev_gray.shape != curr.shape:
            self._prev_gray = curr
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ScreenDiff(
                changed=True,
                diff_ratio=1.0,
                dirty_regions=[BBox(x=origin_x, y=origin_y, width=width, height=height)],
                compute_ms=round(elapsed, 2),
                screen_width=width,
                screen_height=height,
            )

        delta = np.abs(curr - self._prev_gray) > self._pixel_threshold
        self._prev_gray = curr
        changed_pixels = int(np.count_nonzero(delta))
        total_pixels = curr.size
        diff_ratio = changed_pixels / float(total_pixels) if total_pixels else 0.0

        dirty_regions: list[BBox] = []
        if changed_pixels > 0:
            ys, xs = np.where(delta)
            sx = width / float(self._diff_w)
            sy = height / float(self._diff_h)
            x1 = int(xs.min() * sx) + origin_x
            y1 = int(ys.min() * sy) + origin_y
            x2 = int((xs.max() + 1) * sx) + origin_x
            y2 = int((ys.max() + 1) * sy) + origin_y
            dirty_regions.append(
                BBox(x=x1, y=y1, width=max(1, x2 - x1), height=max(1, y2 - y1))
            )

        elapsed = (time.perf_counter() - t0) * 1000.0
        return ScreenDiff(
            changed=diff_ratio > 0.001,
            diff_ratio=round(diff_ratio, 5),
            dirty_regions=dirty_regions,
            compute_ms=round(elapsed, 2),
            screen_width=width,
            screen_height=height,
        )

    def _capture_base64_sync(
        self, bbox: BBox | None, max_dim: int | None, fmt: str
    ) -> tuple[str, int, int, int, int, float, float]:
        with _open_mss() as sct:
            mon0 = sct.monitors[0] if getattr(sct, "monitors", None) else None
            if bbox is not None:
                region = _clamp_region(bbox, mon0)
            else:
                region = mon0
            raw = sct.grab(region)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            origin_x = int(region["left"])
            origin_y = int(region["top"])

        orig_w, orig_h = img.size
        scale_x = 1.0
        scale_y = 1.0
        if max_dim and max(orig_w, orig_h) > max_dim:
            ratio = max_dim / float(max(orig_w, orig_h))
            new_w = max(1, int(round(orig_w * ratio)))
            new_h = max(1, int(round(orig_h * ratio)))
            img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            scale_x = orig_w / float(new_w)
            scale_y = orig_h / float(new_h)

        buf = BytesIO()
        fmt_upper = fmt.upper()
        if fmt_upper == "PNG":
            img.save(buf, format="PNG", optimize=True)
        else:
            img.save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        img_w, img_h = img.size
        return b64, img_w, img_h, origin_x, origin_y, scale_x, scale_y

    def _capture_rgba_sync(
        self, bbox: BBox | None, max_dim: int | None
    ) -> tuple[bytes, int, int, int, int, float, float]:
        with _open_mss() as sct:
            mon0 = sct.monitors[0] if getattr(sct, "monitors", None) else None
            if bbox is not None:
                region = _clamp_region(bbox, mon0)
            else:
                region = mon0
            raw = sct.grab(region)
            img = Image.frombytes("RGBA", raw.size, raw.bgra, "raw", "BGRA")
            origin_x = int(region["left"])
            origin_y = int(region["top"])

        orig_w, orig_h = img.size
        scale_x = 1.0
        scale_y = 1.0
        if max_dim and max(orig_w, orig_h) > max_dim:
            ratio = max_dim / float(max(orig_w, orig_h))
            new_w = max(1, int(round(orig_w * ratio)))
            new_h = max(1, int(round(orig_h * ratio)))
            img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
            scale_x = orig_w / float(new_w)
            scale_y = orig_h / float(new_h)

        img_w, img_h = img.size
        return img.tobytes("raw", "RGBA"), img_w, img_h, origin_x, origin_y, scale_x, scale_y

    def _compute_region_diff_sync(
        self, bbox: BBox, reference_bytes: bytes | None
    ) -> tuple[float, bytes]:
        with _open_mss() as sct:
            region = {
                "left": int(bbox.x),
                "top": int(bbox.y),
                "width": max(4, int(bbox.width)),
                "height": max(4, int(bbox.height)),
            }
            raw = sct.grab(region)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX").convert("L")
            img = img.resize((64, 64), Image.Resampling.BILINEAR)
            curr = np.asarray(img, dtype=np.int16)
            curr_bytes = curr.tobytes()

        if reference_bytes is None or len(reference_bytes) != len(curr_bytes):
            return 1.0, curr_bytes

        prev = np.frombuffer(reference_bytes, dtype=np.int16).reshape(curr.shape)
        delta = np.abs(curr - prev) > self._pixel_threshold
        ratio = float(np.count_nonzero(delta)) / float(curr.size)
        return round(ratio, 5), curr_bytes

    async def compute_diff(self) -> ScreenDiff:
        return await asyncio.to_thread(self._compute_diff_sync)

    async def capture_base64(
        self,
        bbox: BBox | None = None,
        max_dim: int | None = 1280,
        fmt: str = "JPEG",
    ) -> tuple[str, int, int, int, int, float, float]:
        return await asyncio.to_thread(self._capture_base64_sync, bbox, max_dim, fmt)

    async def capture_rgba(
        self,
        bbox: BBox | None = None,
        max_dim: int | None = 1600,
    ) -> tuple[bytes, int, int, int, int, float, float]:
        return await asyncio.to_thread(self._capture_rgba_sync, bbox, max_dim)

    async def compute_region_diff(
        self, bbox: BBox, reference_bytes: bytes | None = None
    ) -> tuple[float, bytes]:
        return await asyncio.to_thread(self._compute_region_diff_sync, bbox, reference_bytes)
