from __future__ import annotations

import asyncio
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
import logging
from pathlib import Path
import time
from typing import Any

from deskpilot_core.models import BBox, ElementSource, UIElement, WindowContext

logger = logging.getLogger("deskpilot.windows.uia")

# UIA ControlType IDs mapped to concise, LLM-friendly role names.
_CONTROL_TYPE_MAP: dict[int, str] = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
}

_INTERACTIVE_ROLES = {
    "Button",
    "CheckBox",
    "ComboBox",
    "Edit",
    "Hyperlink",
    "ListItem",
    "MenuItem",
    "RadioButton",
    "Slider",
    "SplitButton",
    "TabItem",
    "TreeItem",
    "DataItem",
    "Document",
}

_BROWSER_APPS = {
    "firefox.exe",
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
}
_UIA_CONTROL_TYPE_PROPERTY_ID = 30003
_UIA_DOCUMENT_CONTROL_TYPE = 50030
_TREESCOPE_DESCENDANTS = 4
_CONTAINER_ROLES = {"Pane", "Group", "Custom", "Window", "Document"}


def _get_foreground_window_info() -> WindowContext:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    hwnd = int(user32.GetForegroundWindow())
    if not hwnd:
        return WindowContext(title="Desktop", app_name="explorer.exe")

    title_buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title_buf, 512)

    class_buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, class_buf, 256)

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    app_name = ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    proc_handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if proc_handle:
        try:
            exe_buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(proc_handle, 0, exe_buf, ctypes.byref(size)):
                app_name = Path(exe_buf.value).name
        finally:
            kernel32.CloseHandle(proc_handle)

    rect = wintypes.RECT()
    bbox: BBox | None = None
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        w = max(0, rect.right - rect.left)
        h = max(0, rect.bottom - rect.top)
        if w > 0 and h > 0:
            bbox = BBox(x=int(rect.left), y=int(rect.top), width=int(w), height=int(h))

    return WindowContext(
        title=title_buf.value or app_name or "Untitled",
        app_name=app_name,
        pid=int(pid.value),
        hwnd=hwnd,
        bbox=bbox,
        class_name=class_buf.value,
    )


class WinUIAAccessibilityProvider:
    """Windows UI Automation provider pinned to a single dedicated STA COM worker thread."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="deskpilot-uia")
        self._uia: Any = None
        self._uia_mod: Any = None
        self._com_initialized = False

    def _ensure_uia(self) -> tuple[Any, Any]:
        if not self._com_initialized:
            import comtypes

            try:
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            except Exception:
                comtypes.CoInitialize()
            self._com_initialized = True
        if self._uia is None:
            import comtypes.client

            self._uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
            self._uia = comtypes.client.CreateObject(
                "{ff48dba4-60ef-4201-aa87-54103eef594e}",
                interface=self._uia_mod.IUIAutomation,
            )
        return self._uia, self._uia_mod

    def _get_context_sync(self) -> WindowContext:
        return _get_foreground_window_info()

    def _walk_subtree(
        self,
        walker: Any,
        start_node: Any,
        max_nodes: int,
        max_depth: int,
        deadline: float,
        max_siblings: int = 60,
        skip_container_only: bool = True,
    ) -> list[UIElement]:
        elements: list[UIElement] = []
        queue: deque[tuple[Any, int]] = deque([(start_node, 0)])

        while queue and len(elements) < max_nodes and time.perf_counter() < deadline:
            node, depth = queue.popleft()
            try:
                ctrl_type = int(node.CurrentControlType)
                role = _CONTROL_TYPE_MAP.get(ctrl_type, f"Control({ctrl_type})")
                name = (node.CurrentName or "").strip()
                is_offscreen = bool(node.CurrentIsOffscreen)
                is_enabled = bool(node.CurrentIsEnabled)
                rect = node.CurrentBoundingRectangle
                w = int(rect.right - rect.left)
                h = int(rect.bottom - rect.top)
            except Exception:
                continue

            if depth > 0 and not is_offscreen and w >= 4 and h >= 4:
                interactive = role in _INTERACTIVE_ROLES
                if skip_container_only and role in _CONTAINER_ROLES and not name:
                    pass
                elif interactive or name:
                    try:
                        has_focus = bool(node.CurrentHasKeyboardFocus)
                    except Exception:
                        has_focus = False
                    try:
                        auto_id = str(node.CurrentAutomationId or "")
                    except Exception:
                        auto_id = ""
                    elements.append(
                        UIElement(
                            id="e0",
                            role=role,
                            name=name[:120],
                            bbox=BBox(x=int(rect.left), y=int(rect.top), width=w, height=h),
                            source=ElementSource.TREE,
                            enabled=is_enabled,
                            focused=has_focus,
                            interactive=interactive,
                            confidence=1.0,
                            metadata={"automation_id": auto_id} if auto_id else {},
                        )
                    )

            if depth < max_depth:
                try:
                    child = walker.GetFirstChildElement(node)
                    siblings = 0
                    while (
                        child is not None
                        and siblings < max_siblings
                        and time.perf_counter() < deadline
                    ):
                        queue.append((child, depth + 1))
                        siblings += 1
                        child = walker.GetNextSiblingElement(child)
                except Exception:
                    pass
        return elements

    def _find_best_browser_document(self, uia: Any, root: Any) -> Any | None:
        try:
            doc_cond = uia.CreatePropertyCondition(
                _UIA_CONTROL_TYPE_PROPERTY_ID, _UIA_DOCUMENT_CONTROL_TYPE
            )
            docs = root.FindAll(_TREESCOPE_DESCENDANTS, doc_cond)
            if docs is None or docs.Length == 0:
                return None

            best_doc = None
            best_score = -1
            for i in range(min(int(docs.Length), 16)):
                cand = docs.GetElement(i)
                try:
                    if bool(cand.CurrentIsOffscreen):
                        continue
                    rect = cand.CurrentBoundingRectangle
                    w = int(rect.right - rect.left)
                    h = int(rect.bottom - rect.top)
                    if w < 300 or h < 200:
                        continue
                    # Prefer deepest / content-viewport document (higher top y and larger area).
                    score = (w * h) + (int(rect.top) * 500) + (i * 1000)
                    if score > best_score:
                        best_score = score
                        best_doc = cand
                except Exception:
                    continue
            return best_doc
        except Exception:
            return None

    def _get_tree_sync(
        self, max_elements: int, max_depth: int, timeout_ms: int
    ) -> tuple[WindowContext, list[UIElement]]:
        window = _get_foreground_window_info()
        if not window.hwnd:
            return window, []

        try:
            uia, _ = self._ensure_uia()
            root = uia.ElementFromHandle(window.hwnd)
        except Exception as exc:
            logger.debug("UIA ElementFromHandle failed for hwnd=%s: %s", window.hwnd, exc)
            return window, []

        if root is None:
            return window, []

        walker = uia.ControlViewWalker
        deadline = time.perf_counter() + (max(100, timeout_ms) / 1000.0)
        elements: list[UIElement] = []

        is_browser = window.app_name.lower() in _BROWSER_APPS
        doc_node = self._find_best_browser_document(uia, root) if is_browser else None

        if doc_node is not None:
            dom_budget = max(10, int(max_elements * 0.8))
            chrome_budget = max(4, min(12, max_elements - dom_budget))
            dom_elements = self._walk_subtree(
                walker,
                doc_node,
                max_nodes=dom_budget,
                max_depth=max(max_depth, 16),
                deadline=deadline,
                max_siblings=80,
            )
            chrome_elements = self._walk_subtree(
                walker,
                root,
                max_nodes=chrome_budget,
                max_depth=min(max_depth, 5),
                deadline=deadline,
                max_siblings=40,
            )
            seen: set[tuple[str, str, int, int]] = set()
            for el in dom_elements + chrome_elements:
                key = (el.role, el.name, el.bbox.x, el.bbox.y)
                if key not in seen:
                    seen.add(key)
                    elements.append(el)
        else:
            elements = self._walk_subtree(
                walker,
                root,
                max_nodes=max_elements,
                max_depth=max_depth,
                deadline=deadline,
                max_siblings=60,
            )

        # Prioritize interactive elements with names first while preserving relative order.
        elements.sort(key=lambda el: (not el.interactive, not el.name))
        for idx, el in enumerate(elements[:max_elements], start=1):
            el.id = f"e{idx}"
        return window, elements[:max_elements]

    async def get_active_window_context(self) -> WindowContext:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._get_context_sync)

    async def get_active_window_tree(
        self, max_elements: int = 80, max_depth: int = 8, timeout_ms: int = 650
    ) -> tuple[WindowContext, list[UIElement]]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor, self._get_tree_sync, max_elements, max_depth, timeout_ms
        )

    def _cleanup_com_sync(self) -> None:
        import gc

        self._uia = None
        self._uia_mod = None
        gc.collect()

    def close(self) -> None:
        try:
            self._executor.submit(self._cleanup_com_sync).result(timeout=1.0)
        except Exception:
            pass
        self._executor.shutdown(wait=False)
