from __future__ import annotations

import asyncio
import logging
import subprocess

from deskpilot_core.models import BBox, ElementSource, UIElement, WindowContext

logger = logging.getLogger("deskpilot.linux.atspi")


class LinuxATSPIAccessibilityProvider:
    """Linux AT-SPI2 accessibility provider with xdotool fallback."""

    def _get_context_sync(self) -> WindowContext:
        title = "Linux Window"
        app_name = "unknown"
        pid = 0
        try:
            win_id = subprocess.check_output(["xdotool", "getactivewindow"], text=True, timeout=0.6).strip()
            title = subprocess.check_output(["xdotool", "getwindowname", win_id], text=True, timeout=0.6).strip()
            pid_str = subprocess.check_output(["xdotool", "getwindowpid", win_id], text=True, timeout=0.6).strip()
            pid = int(pid_str) if pid_str.isdigit() else 0
            if pid:
                comm = subprocess.check_output(["ps", "-p", str(pid), "-o", "comm="], text=True, timeout=0.6).strip()
                app_name = comm or app_name
        except Exception:
            pass
        return WindowContext(title=title, app_name=app_name, pid=pid)

    def _get_tree_sync(
        self, max_elements: int, max_depth: int, timeout_ms: int
    ) -> tuple[WindowContext, list[UIElement]]:
        window = self._get_context_sync()
        elements: list[UIElement] = []
        try:
            import pyatspi  # type: ignore

            desktop = pyatspi.Registry.getDesktop(0)
            for app in desktop:
                for frame in app:
                    try:
                        state = frame.getState()
                        if not state.contains(pyatspi.STATE_ACTIVE):
                            continue
                        window.title = frame.name or window.title
                        window.app_name = app.name or window.app_name
                        self._walk_atspi(frame, elements, max_elements, max_depth, 0)
                        return window, elements
                    except Exception:
                        continue
        except ImportError:
            logger.debug("pyatspi not installed; returning active window context only.")
        except Exception as exc:
            logger.debug("AT-SPI walk failed: %s", exc)
        return window, elements

    def _walk_atspi(
        self, node: object, out: list[UIElement], max_elements: int, max_depth: int, depth: int
    ) -> None:
        if len(out) >= max_elements or depth > max_depth:
            return
        try:
            comp = node.queryComponent()  # type: ignore[attr-defined]
            ext = comp.getExtents(0)
            if depth > 0 and ext.width >= 4 and ext.height >= 4:
                out.append(
                    UIElement(
                        id=f"e{len(out) + 1}",
                        role=str(node.getRoleName()),  # type: ignore[attr-defined]
                        name=str(node.name or "")[:120],  # type: ignore[attr-defined]
                        bbox=BBox(x=int(ext.x), y=int(ext.y), width=int(ext.width), height=int(ext.height)),
                        source=ElementSource.TREE,
                    )
                )
        except Exception:
            pass

        try:
            for child in node:  # type: ignore[attr-defined]
                if len(out) >= max_elements:
                    break
                self._walk_atspi(child, out, max_elements, max_depth, depth + 1)
        except Exception:
            pass

    async def get_active_window_context(self) -> WindowContext:
        return await asyncio.to_thread(self._get_context_sync)

    async def get_active_window_tree(
        self, max_elements: int = 80, max_depth: int = 8, timeout_ms: int = 650
    ) -> tuple[WindowContext, list[UIElement]]:
        return await asyncio.to_thread(self._get_tree_sync, max_elements, max_depth, timeout_ms)
