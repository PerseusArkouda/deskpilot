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
_UIA_IS_OFFSCREEN_PROPERTY_ID = 30022
_UIA_MENU_CONTROL_TYPE = 50009
_UIA_MENUBAR_CONTROL_TYPE = 50010
_UIA_TAB_CONTROL_TYPE = 50018
_UIA_TAB_ITEM_CONTROL_TYPE = 50019
_UIA_TOOLBAR_CONTROL_TYPE = 50021
_UIA_DOCUMENT_CONTROL_TYPE = 50030
_UIA_WINDOW_CONTROL_TYPE = 50032
_UIA_PANE_CONTROL_TYPE = 50033
_UIA_TITLEBAR_CONTROL_TYPE = 50037
_TREESCOPE_CHILDREN = 2
_TREESCOPE_DESCENDANTS = 4
_CONTAINER_ROLES = {"Pane", "Group", "Custom", "Window", "Document"}
_OFFSCREEN_SKIP_DESCEND_TYPES = {
    _UIA_MENU_CONTROL_TYPE,
    _UIA_TAB_ITEM_CONTROL_TYPE,
    _UIA_DOCUMENT_CONTROL_TYPE,
    _UIA_WINDOW_CONTROL_TYPE,
    _UIA_PANE_CONTROL_TYPE,
}
_DOC_BFS_SKIP_TYPES = {
    _UIA_MENU_CONTROL_TYPE,
    _UIA_MENUBAR_CONTROL_TYPE,
    _UIA_TAB_CONTROL_TYPE,
    _UIA_TAB_ITEM_CONTROL_TYPE,
    _UIA_TOOLBAR_CONTROL_TYPE,
    _UIA_TITLEBAR_CONTROL_TYPE,
}
_CHROME_BFS_SKIP_TYPES = {
    _UIA_MENU_CONTROL_TYPE,
    _UIA_MENUBAR_CONTROL_TYPE,
    _UIA_DOCUMENT_CONTROL_TYPE,
    _UIA_TITLEBAR_CONTROL_TYPE,
}
_CHROME_INTERACTIVE_CONTROL_TYPES = {
    50000,  # Button
    50002,  # CheckBox
    50003,  # ComboBox
    50004,  # Edit
    50005,  # Hyperlink
    50007,  # ListItem
    50011,  # MenuItem
    50013,  # RadioButton
    _UIA_TAB_ITEM_CONTROL_TYPE,
    50031,  # SplitButton
}
_CHROME_KEY_CONTROL_HINTS = (
    "search and manage tabs",
    "search tabs",
    "new tab",
    "address",
    "search with",
    "back",
    "forward",
    "reload",
)
_CHROME_NOISE_NAMES = frozenset(
    {"close tab", "scroll backwards", "scroll forwards", "mute tab"}
)


def _is_private_use_glyph_only(name: str) -> bool:
    """Return True if non-empty text contains only Unicode PUA icon glyphs and whitespace."""
    return bool(name) and all((0xE000 <= ord(ch) <= 0xF8FF) or ch.isspace() for ch in name)


def _node_to_ui_element(
    node: Any,
    role: str,
    name: str,
    rect: Any,
    w: int,
    h: int,
    is_enabled: bool,
    interactive: bool,
) -> UIElement:
    try:
        has_focus = bool(node.CurrentHasKeyboardFocus)
    except Exception:
        has_focus = False
    try:
        auto_id = str(node.CurrentAutomationId or "")
    except Exception:
        auto_id = ""
    return UIElement(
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
        skip_named_containers: bool = False,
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

            if depth > 0 and is_offscreen and ctrl_type in _OFFSCREEN_SKIP_DESCEND_TYPES:
                continue

            if depth > 0 and not is_offscreen and w >= 4 and h >= 4:
                interactive = role in _INTERACTIVE_ROLES
                if role in _CONTAINER_ROLES and (
                    skip_named_containers or (skip_container_only and not name)
                ):
                    pass
                elif interactive or name:
                    elements.append(
                        _node_to_ui_element(node, role, name, rect, w, h, is_enabled, interactive)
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

    def _pick_best_document(self, candidates: list[Any]) -> Any | None:
        best_doc = None
        best_score = -1
        for idx, cand in enumerate(candidates):
            try:
                if bool(cand.CurrentIsOffscreen):
                    continue
                rect = cand.CurrentBoundingRectangle
                w = int(rect.right - rect.left)
                h = int(rect.bottom - rect.top)
                if w < 300 or h < 200:
                    continue
                # Prefer deepest / content-viewport document (higher top y and larger area).
                score = (w * h) + (int(rect.top) * 500) + (idx * 1000)
                if score > best_score:
                    best_score = score
                    best_doc = cand
            except Exception:
                continue
        return best_doc

    def _find_best_browser_document(
        self, uia: Any, walker: Any, root: Any, deadline: float | None = None
    ) -> Any | None:
        # Fast path: visible-container BFS avoids scanning dozens of hidden background tabs (~30ms).
        now = time.perf_counter()
        doc_deadline = min(deadline, now + 0.18) if deadline is not None else (now + 0.18)
        bfs_candidates: list[Any] = []
        queue: deque[tuple[Any, int]] = deque([(root, 0)])
        while queue and time.perf_counter() < doc_deadline:
            node, depth = queue.popleft()
            if depth > 0:
                try:
                    if bool(node.CurrentIsOffscreen):
                        continue
                    ctrl_type = int(node.CurrentControlType)
                    if ctrl_type in _DOC_BFS_SKIP_TYPES:
                        continue
                    rect = node.CurrentBoundingRectangle
                    w = int(rect.right - rect.left)
                    h = int(rect.bottom - rect.top)
                    if ctrl_type == _UIA_DOCUMENT_CONTROL_TYPE:
                        if w >= 300 and h >= 200:
                            bfs_candidates.append(node)
                        continue
                    if w < 300 or h < 200:
                        continue
                except Exception:
                    continue

            if depth < 6:
                try:
                    child = walker.GetFirstChildElement(node)
                    siblings = 0
                    while (
                        child is not None
                        and siblings < 80
                        and time.perf_counter() < doc_deadline
                    ):
                        queue.append((child, depth + 1))
                        siblings += 1
                        child = walker.GetNextSiblingElement(child)
                except Exception:
                    pass

        picked = self._pick_best_document(bfs_candidates)
        if picked is not None:
            return picked

        # Fallback path: UIA FindAll with IsOffscreen == False and higher cap for multi-tab browsers.
        try:
            doc_cond = uia.CreatePropertyCondition(
                _UIA_CONTROL_TYPE_PROPERTY_ID, _UIA_DOCUMENT_CONTROL_TYPE
            )
            if hasattr(uia, "CreateAndCondition"):
                vis_cond = uia.CreatePropertyCondition(_UIA_IS_OFFSCREEN_PROPERTY_ID, False)
                doc_cond = uia.CreateAndCondition(doc_cond, vis_cond)
            docs = root.FindAll(_TREESCOPE_DESCENDANTS, doc_cond)
            if docs is None or docs.Length == 0:
                return None
            fallback_candidates = [docs.GetElement(i) for i in range(min(int(docs.Length), 64))]
            return self._pick_best_document(fallback_candidates)
        except Exception:
            return None

    def _extract_browser_chrome(
        self,
        uia: Any,
        walker: Any,
        root: Any,
        max_nodes: int,
        max_depth: int,
        deadline: float,
    ) -> list[UIElement]:
        """Extract visible browser tabs and toolbar controls before DOM traversal can starve them."""
        containers: list[Any] = []
        bfs_depth_limit = min(max_depth, 5)

        # Fast direct-children check (~7ms on Firefox).
        if hasattr(uia, "CreateOrCondition"):
            try:
                direct_cond = uia.CreateOrCondition(
                    uia.CreatePropertyCondition(
                        _UIA_CONTROL_TYPE_PROPERTY_ID, _UIA_TOOLBAR_CONTROL_TYPE
                    ),
                    uia.CreatePropertyCondition(
                        _UIA_CONTROL_TYPE_PROPERTY_ID, _UIA_TAB_CONTROL_TYPE
                    ),
                )
                direct_nodes = root.FindAll(_TREESCOPE_CHILDREN, direct_cond)
                if direct_nodes is not None:
                    for idx in range(int(direct_nodes.Length)):
                        node = direct_nodes.GetElement(idx)
                        try:
                            if bool(node.CurrentIsOffscreen):
                                continue
                            rect = node.CurrentBoundingRectangle
                            w = int(rect.right - rect.left)
                            h = int(rect.bottom - rect.top)
                            if w >= 40 and h >= 10:
                                containers.append(node)
                        except Exception:
                            continue
            except Exception:
                containers = []

        # Shallow BFS fallback for Chromium/Edge where ToolBar/Tab live under Pane wrappers.
        if not containers:
            queue: deque[tuple[Any, int]] = deque([(root, 0)])
            while queue and time.perf_counter() < deadline:
                node, depth = queue.popleft()
                if depth > 0:
                    try:
                        if bool(node.CurrentIsOffscreen):
                            continue
                        ctrl_type = int(node.CurrentControlType)
                        if ctrl_type in _CHROME_BFS_SKIP_TYPES:
                            continue
                        rect = node.CurrentBoundingRectangle
                        w = int(rect.right - rect.left)
                        h = int(rect.bottom - rect.top)
                        if ctrl_type in (_UIA_TOOLBAR_CONTROL_TYPE, _UIA_TAB_CONTROL_TYPE):
                            if w >= 40 and h >= 10:
                                containers.append(node)
                            continue
                    except Exception:
                        continue

                if depth < bfs_depth_limit:
                    try:
                        child = walker.GetFirstChildElement(node)
                        siblings = 0
                        while (
                            child is not None
                            and siblings < 60
                            and time.perf_counter() < deadline
                        ):
                            queue.append((child, depth + 1))
                            siblings += 1
                            child = walker.GetNextSiblingElement(child)
                    except Exception:
                        pass

        items: list[UIElement] = []
        seen: set[tuple[str, str, int, int]] = set()
        if containers:
            try:
                if hasattr(uia, "CreateTrueCondition"):
                    cond_visible = uia.CreateTrueCondition()
                else:
                    cond_visible = uia.CreatePropertyCondition(_UIA_IS_OFFSCREEN_PROPERTY_ID, False)
            except Exception:
                cond_visible = None

            if cond_visible is not None:
                for container in containers:
                    if time.perf_counter() >= deadline:
                        break
                    try:
                        found = container.FindAll(_TREESCOPE_DESCENDANTS, cond_visible)
                    except Exception:
                        continue
                    if found is None:
                        continue
                    for idx in range(int(found.Length)):
                        if time.perf_counter() >= deadline:
                            break
                        try:
                            el = found.GetElement(idx)
                            ctrl_type = int(el.CurrentControlType)
                            if ctrl_type not in _CHROME_INTERACTIVE_CONTROL_TYPES:
                                continue
                            is_offscreen = bool(el.CurrentIsOffscreen)
                            is_tab = ctrl_type == _UIA_TAB_ITEM_CONTROL_TYPE
                            if is_offscreen and not is_tab:
                                continue
                            rect = el.CurrentBoundingRectangle
                            w = int(rect.right - rect.left)
                            h = int(rect.bottom - rect.top)
                            if is_offscreen:
                                w, h = max(1, w), max(1, h)
                            elif w < 4 or h < 4:
                                continue
                            name = (el.CurrentName or "").strip()
                            if not name or _is_private_use_glyph_only(name):
                                continue
                            is_enabled = bool(el.CurrentIsEnabled)
                            role = _CONTROL_TYPE_MAP.get(ctrl_type, f"Control({ctrl_type})")
                            key = (role, name, int(rect.left), int(rect.top))
                            if key in seen:
                                continue
                            seen.add(key)
                            ui_el = _node_to_ui_element(
                                el, role, name, rect, w, h, is_enabled, True
                            )
                            if role == "TabItem":
                                ui_el.metadata["browser_tab"] = True
                                if is_offscreen:
                                    ui_el.metadata["offscreen"] = True
                                    ui_el.interactive = False
                            items.append(ui_el)
                        except Exception:
                            continue

        if not items:
            return self._walk_subtree(
                walker,
                root,
                max_nodes=max_nodes,
                max_depth=bfs_depth_limit,
                deadline=deadline,
                max_siblings=60,
            )

        if len(items) > max_nodes:
            tabs: list[UIElement] = []
            key_controls: list[UIElement] = []
            other_controls: list[UIElement] = []
            noise_controls: list[UIElement] = []
            for el in items:
                if el.role == "TabItem":
                    tabs.append(el)
                    continue
                lower_name = el.name.strip().lower()
                if lower_name in _CHROME_NOISE_NAMES:
                    noise_controls.append(el)
                elif el.role in ("Edit", "ComboBox") or any(
                    hint in lower_name for hint in _CHROME_KEY_CONTROL_HINTS
                ):
                    key_controls.append(el)
                else:
                    other_controls.append(el)

            reserved_keys = (
                key_controls[: min(len(key_controls), 4)] if max_nodes >= 10 else []
            )
            tab_budget = max(0, max_nodes - len(reserved_keys))
            if tab_budget == 0:
                kept_tabs: list[UIElement] = []
            elif len(tabs) > tab_budget:
                # Keep rightmost/newest visible tabs so recently opened tabs aren't clipped.
                kept_tabs = tabs[-tab_budget:]
            else:
                kept_tabs = tabs

            combined = (
                kept_tabs
                + reserved_keys
                + key_controls[len(reserved_keys) :]
                + other_controls
                + noise_controls
            )
            items = combined[:max_nodes]

        return items

    def _collect_same_pid_popups(
        self,
        uia: Any,
        walker: Any,
        window: WindowContext,
        max_depth: int,
        deadline: float,
    ) -> list[UIElement]:
        """Walk up to 2 visible, uncloaked top-level windows of the foreground PID (popups/menus)."""
        if not window.pid or time.perf_counter() >= deadline:
            return []
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        candidates: list[tuple[int, int, int]] = []  # (hwnd, w, h)

        enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: Any, _lparam: Any) -> bool:
            try:
                h_int = int(hwnd or 0)
                if not h_int or h_int == window.hwnd or not user32.IsWindowVisible(hwnd):
                    return True
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if int(pid.value) != int(window.pid):
                    return True
                cloaked = wintypes.DWORD(0)
                if (
                    dwmapi.DwmGetWindowAttribute(
                        hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
                    )
                    == 0
                    and cloaked.value
                ):
                    return True
                rect = wintypes.RECT()
                if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return True
                w = int(rect.right - rect.left)
                h = int(rect.bottom - rect.top)
                if w >= 20 and h >= 20:
                    candidates.append((h_int, w, h))
            except Exception:
                pass
            return True

        user32.EnumWindows(enum_proc_type(_cb), 0)
        if not candidates:
            return []
        # Prefer small popup overlays over large secondary windows.
        candidates.sort(key=lambda c: (not (c[1] < 1200 or c[2] < 1000), c[1] * c[2]))

        try:
            cond_visible = uia.CreatePropertyCondition(_UIA_IS_OFFSCREEN_PROPERTY_ID, False)
        except Exception:
            cond_visible = None

        results: list[UIElement] = []
        seen: set[tuple[str, str, int, int]] = set()
        for hwnd, _w, _h in candidates[:2]:
            if time.perf_counter() >= deadline:
                break
            try:
                node = uia.ElementFromHandle(hwnd)
                if node is None:
                    continue
            except Exception:
                continue
            els: list[UIElement] = []
            if cond_visible is not None and hasattr(node, "FindAll"):
                try:
                    found = node.FindAll(_TREESCOPE_DESCENDANTS, cond_visible)
                    count = int(found.Length) if found is not None else 0
                    for idx in range(count):
                        if len(els) >= 40 or time.perf_counter() >= deadline:
                            break
                        try:
                            el = found.GetElement(idx)
                            ctrl_type = int(el.CurrentControlType)
                            if bool(el.CurrentIsOffscreen):
                                continue
                            name = (el.CurrentName or "").strip()
                            interactive = ctrl_type in _CHROME_INTERACTIVE_CONTROL_TYPES
                            if not interactive and not name:
                                continue
                            if name and _is_private_use_glyph_only(name):
                                continue
                            rect = el.CurrentBoundingRectangle
                            w = int(rect.right - rect.left)
                            h = int(rect.bottom - rect.top)
                            if w < 4 or h < 4:
                                continue
                            role = _CONTROL_TYPE_MAP.get(ctrl_type, f"Control({ctrl_type})")
                            els.append(
                                _node_to_ui_element(
                                    el, role, name, rect, w, h, bool(el.CurrentIsEnabled), interactive
                                )
                            )
                        except Exception:
                            continue
                except Exception:
                    els = []
            if not els:
                try:
                    els = self._walk_subtree(
                        walker,
                        node,
                        max_nodes=40,
                        max_depth=max_depth,
                        deadline=deadline,
                    )
                except Exception:
                    continue
            for el in els:
                key = (el.role, el.name, el.bbox.x, el.bbox.y)
                if key not in seen:
                    seen.add(key)
                    results.append(el)
        return results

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
        doc_node = (
            self._find_best_browser_document(uia, walker, root, deadline=deadline)
            if is_browser
            else None
        )

        if is_browser:
            chrome_deadline = min(
                deadline,
                time.perf_counter() + min(0.20, max(0.08, timeout_ms / 3000.0)),
            )
            min_dom_budget = max(14, int(max_elements * 0.45)) if doc_node is not None else 0
            max_chrome_budget = (
                max(16, max_elements - min_dom_budget) if doc_node is not None else max_elements
            )
            chrome_elements = self._extract_browser_chrome(
                uia,
                walker,
                root,
                max_nodes=max_chrome_budget,
                max_depth=max_depth,
                deadline=chrome_deadline,
            )

            extra_elements: list[UIElement] = []
            if doc_node is not None:
                dom_budget = max(12, max_elements - len(chrome_elements))
                extra_elements = self._walk_subtree(
                    walker,
                    doc_node,
                    max_nodes=dom_budget,
                    max_depth=max(max_depth, 16),
                    deadline=deadline,
                    max_siblings=80,
                    skip_named_containers=True,
                )
                ordered_source = extra_elements + chrome_elements
            elif len(chrome_elements) < max_elements and time.perf_counter() < deadline:
                extra_elements = self._walk_subtree(
                    walker,
                    root,
                    max_nodes=max_elements - len(chrome_elements),
                    max_depth=max_depth,
                    deadline=deadline,
                    max_siblings=60,
                )
                ordered_source = chrome_elements + extra_elements
            else:
                ordered_source = chrome_elements

            seen: set[tuple[str, str, int, int]] = set()
            for el in ordered_source:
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

        # Unactivated same-PID popups/dropdowns are prepended so they are never truncated away.
        try:
            popup_elements = self._collect_same_pid_popups(
                uia, walker, window, max_depth=max_depth, deadline=deadline
            )
        except Exception as exc:
            logger.debug("Same-PID popup enumeration failed: %s", exc)
            popup_elements = []
        if popup_elements:
            seen_keys: set[tuple[str, str, int, int]] = set()
            merged: list[UIElement] = []
            for el in popup_elements + elements:
                key = (el.role, el.name, el.bbox.x, el.bbox.y)
                if key not in seen_keys:
                    seen_keys.add(key)
                    merged.append(el)
            elements = merged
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
