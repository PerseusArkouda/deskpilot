from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Callable

logger = logging.getLogger("deskpilot.killswitch")


class GlobalKillSwitchMonitor:
    """Monitors global emergency hotkeys (double-Esc, Ctrl+Alt+K) and user mouse overrides."""

    def __init__(self, double_esc_window_ms: int = 450, mouse_override_px: int = 120) -> None:
        self._double_esc_window_s = max(0.15, double_esc_window_ms / 1000.0)
        self._mouse_override_px = max(25, mouse_override_px)
        self._on_trigger: Callable[[str], Any] | None = None
        self._kb_listener: Any = None
        self._mouse_listener: Any = None
        self._last_esc_ts = 0.0
        self._ctrl_down = False
        self._alt_down = False
        self._lock = threading.Lock()
        self._guard_active = False
        self._guard_expected: tuple[int, int] | None = None
        self._guard_path: list[tuple[int, int]] = []
        self._guard_started_at = 0.0
        self._running = False

    def update_thresholds(self, double_esc_window_ms: int, mouse_override_px: int) -> None:
        with self._lock:
            self._double_esc_window_s = max(0.15, double_esc_window_ms / 1000.0)
            self._mouse_override_px = max(25, mouse_override_px)

    def begin_action_guard(
        self,
        expected_x: int | None,
        expected_y: int | None,
        start_x: int | None = None,
        start_y: int | None = None,
        end_x: int | None = None,
        end_y: int | None = None,
    ) -> None:
        with self._lock:
            self._guard_active = expected_x is not None and expected_y is not None
            self._guard_expected = (expected_x, expected_y) if self._guard_active else None
            path: list[tuple[int, int]] = []
            if self._guard_active:
                if start_x is not None and start_y is not None:
                    path.append((int(start_x), int(start_y)))
                path.append((int(expected_x), int(expected_y)))  # type: ignore[arg-type]
                if end_x is not None and end_y is not None:
                    path.append((int(end_x), int(end_y)))
            self._guard_path = path
            self._guard_started_at = time.monotonic()

    def end_action_guard(self) -> None:
        with self._lock:
            self._guard_active = False
            self._guard_expected = None
            self._guard_path = []

    @staticmethod
    def _dist_to_segment(px: float, py: float, a: tuple[int, int], b: tuple[int, int]) -> float:
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        seg_len2 = dx * dx + dy * dy
        if seg_len2 == 0:
            return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len2))
        cx, cy = ax + t * dx, ay + t * dy
        return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5

    def _fire(self, reason: str) -> None:
        if self._on_trigger:
            try:
                self._on_trigger(reason)
            except Exception as exc:
                logger.debug("Kill-switch callback error: %s", exc)

    def start(self, on_trigger: Callable[[str], Any]) -> None:
        self._on_trigger = on_trigger
        if self._running or os.environ.get("DESKPILOT_HEADLESS") == "1":
            return
        try:
            from pynput import keyboard, mouse
        except Exception as exc:
            logger.warning("pynput unavailable; global kill-switch hotkeys disabled: %s", exc)
            return

        def on_press(key: Any) -> None:
            now = time.monotonic()
            if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                self._ctrl_down = True
            elif key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
                self._alt_down = True
            elif key == keyboard.Key.esc:
                if now - self._last_esc_ts <= self._double_esc_window_s:
                    self._last_esc_ts = 0.0
                    self._fire("double_esc_hotkey")
                else:
                    self._last_esc_ts = now
            else:
                char = getattr(key, "char", None)
                if char and char.lower() == "k" and self._ctrl_down and self._alt_down:
                    self._fire("ctrl_alt_k_hotkey")

        def on_release(key: Any) -> None:
            if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                self._ctrl_down = False
            elif key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
                self._alt_down = False

        def on_move(x: int, y: int) -> None:
            with self._lock:
                if not self._guard_active or self._guard_expected is None:
                    return
                if time.monotonic() - self._guard_started_at < 0.12:
                    return
                ex, ey = self._guard_expected
                threshold = self._mouse_override_px
                path = list(self._guard_path)
            if len(path) >= 2:
                deviation = min(
                    self._dist_to_segment(x, y, path[i], path[i + 1]) for i in range(len(path) - 1)
                )
            else:
                deviation = ((x - ex) ** 2 + (y - ey) ** 2) ** 0.5
            if deviation > threshold:
                self.end_action_guard()
                self._fire("user_mouse_override")

        try:
            self._kb_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
            self._mouse_listener = mouse.Listener(on_move=on_move)
            self._kb_listener.daemon = True
            self._mouse_listener.daemon = True
            self._kb_listener.start()
            self._mouse_listener.start()
            self._running = True
        except Exception as exc:
            logger.warning("Failed to start global input listeners: %s", exc)
            self.stop()

    def stop(self) -> None:
        self._running = False
        for listener in (self._kb_listener, self._mouse_listener):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass
        self._kb_listener = None
        self._mouse_listener = None
