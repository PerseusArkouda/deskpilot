from __future__ import annotations

import asyncio
import logging
import subprocess

from deskpilot_core.models import BBox, ElementSource, UIElement, WindowContext

logger = logging.getLogger("deskpilot.macos.ax")


class MacAXAccessibilityProvider:
    """macOS Accessibility (AXUIElement / AppleScript fallback) provider."""

    def _get_context_sync(self) -> WindowContext:
        try:
            from AppKit import NSWorkspace  # type: ignore

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            name = str(app.localizedName() or "") if app else ""
            pid = int(app.processIdentifier()) if app else 0
            return WindowContext(title=name or "Active Window", app_name=name, pid=pid)
        except Exception:
            pass

        try:
            script = (
                'tell application "System Events" to get {name, title of front window} '
                "of first application process whose frontmost is true"
            )
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=1.0)
            if res.returncode == 0 and res.stdout.strip():
                parts = [p.strip() for p in res.stdout.strip().split(",", 1)]
                app_name = parts[0]
                title = parts[1] if len(parts) > 1 else app_name
                return WindowContext(title=title, app_name=app_name)
        except Exception as exc:
            logger.debug("macOS context fallback failed: %s", exc)

        return WindowContext(title="macOS Window", app_name="unknown")

    def _get_tree_sync(
        self, max_elements: int, max_depth: int, timeout_ms: int
    ) -> tuple[WindowContext, list[UIElement]]:
        window = self._get_context_sync()
        elements: list[UIElement] = []
        try:
            import ApplicationServices as AS  # type: ignore

            if not AS.AXIsProcessTrusted():
                logger.warning("macOS Accessibility permission not granted for DeskPilot.")
                return window, elements

            if window.pid:
                app_ref = AS.AXUIElementCreateApplication(window.pid)
                err, focused_win = AS.AXUIElementCopyAttributeValue(
                    app_ref, "AXFocusedWindow", None
                )
                if err == 0 and focused_win is not None:
                    _, title_val = AS.AXUIElementCopyAttributeValue(focused_win, "AXTitle", None)
                    if title_val:
                        window.title = str(title_val)
                    self._walk_ax(focused_win, elements, max_elements, max_depth, 0)
        except ImportError:
            logger.debug("pyobjc-framework-ApplicationServices not installed; returning window context only.")
        except Exception as exc:
            logger.debug("macOS AX walk error: %s", exc)
        return window, elements

    def _walk_ax(
        self, node: object, out: list[UIElement], max_elements: int, max_depth: int, depth: int
    ) -> None:
        if len(out) >= max_elements or depth > max_depth:
            return
        import ApplicationServices as AS  # type: ignore

        _, role = AS.AXUIElementCopyAttributeValue(node, "AXRole", None)
        _, title = AS.AXUIElementCopyAttributeValue(node, "AXTitle", None)
        _, pos = AS.AXUIElementCopyAttributeValue(node, "AXPosition", None)
        _, size = AS.AXUIElementCopyAttributeValue(node, "AXSize", None)

        if depth > 0 and pos is not None and size is not None:
            try:
                ok_p, pt = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
                ok_s, sz = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
                if ok_p and ok_s and sz.width >= 4 and sz.height >= 4:
                    out.append(
                        UIElement(
                            id=f"e{len(out) + 1}",
                            role=str(role or "Element").replace("AX", ""),
                            name=str(title or "")[:120],
                            bbox=BBox(x=int(pt.x), y=int(pt.y), width=int(sz.width), height=int(sz.height)),
                            source=ElementSource.TREE,
                        )
                    )
            except Exception:
                pass

        _, children = AS.AXUIElementCopyAttributeValue(node, "AXChildren", None)
        if children:
            for child in list(children)[:40]:
                if len(out) >= max_elements:
                    break
                self._walk_ax(child, out, max_elements, max_depth, depth + 1)

    async def get_active_window_context(self) -> WindowContext:
        return await asyncio.to_thread(self._get_context_sync)

    async def get_active_window_tree(
        self, max_elements: int = 80, max_depth: int = 8, timeout_ms: int = 650
    ) -> tuple[WindowContext, list[UIElement]]:
        return await asyncio.to_thread(self._get_tree_sync, max_elements, max_depth, timeout_ms)
