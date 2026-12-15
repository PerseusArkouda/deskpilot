from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import subprocess
import webbrowser

from deskpilot_core.models import BBox, WindowActionType, WindowInfo

_SW_MAXIMIZE = 3
_SW_MINIMIZE = 6
_SW_RESTORE = 9
_WM_CLOSE = 0x0010
_SPI_GETWORKAREA = 0x0030
_DWMWA_CLOAKED = 14
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002

_APP_ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "wt": "wt.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "settings": "ms-settings:",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "firefox": "firefox.exe",
    "mozilla firefox": "firefox.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "msedge": "msedge.exe",
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "spotify": "spotify",
    "discord": "discord",
}


def _query_process_name(pid: int) -> str:
    if not pid:
        return ""
    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _is_cloaked(hwnd: int) -> bool:
    try:
        dwmapi = ctypes.windll.dwmapi
        cloaked = wintypes.DWORD(0)
        res = dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return res == 0 and cloaked.value != 0
    except Exception:
        return False


def _window_info_for_hwnd(hwnd: int, fg_hwnd: int) -> WindowInfo | None:
    user32 = ctypes.windll.user32
    if not hwnd or not user32.IsWindowVisible(hwnd):
        return None
    ex_style = int(user32.GetWindowLongW(hwnd, _GWL_EXSTYLE))
    if ex_style & _WS_EX_TOOLWINDOW:
        return None
    if _is_cloaked(hwnd):
        return None

    title_buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title_buf, 512)
    title = title_buf.value.strip()
    if not title:
        return None

    class_buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, class_buf, 256)

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    app_name = _query_process_name(int(pid.value))

    rect = wintypes.RECT()
    bbox: BBox | None = None
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        w = max(0, int(rect.right - rect.left))
        h = max(0, int(rect.bottom - rect.top))
        if w > 0 and h > 0:
            bbox = BBox(x=int(rect.left), y=int(rect.top), width=w, height=h)

    return WindowInfo(
        hwnd=int(hwnd),
        pid=int(pid.value),
        title=title,
        app_name=app_name,
        class_name=class_buf.value,
        bbox=bbox,
        is_active=(int(hwnd) == int(fg_hwnd)),
        is_minimized=bool(user32.IsIconic(hwnd)),
        is_maximized=bool(user32.IsZoomed(hwnd)),
    )


def _match_score(win: WindowInfo, target: str) -> float:
    q = target.strip().lower()
    if not q:
        return 0.0
    app_stem = Path(win.app_name).stem.lower()
    app_full = win.app_name.lower()
    title = win.title.lower()

    if q in (app_stem, app_full, title):
        return 1.0
    if q in app_stem or q in title:
        # Prefer active/non-minimized match slightly when multiple windows match
        return 0.85 + (0.05 if win.is_active else 0.0)
    q_tokens = set(q.split())
    w_tokens = set(f"{app_stem} {title}".split())
    if q_tokens and w_tokens:
        overlap = len(q_tokens & w_tokens) / float(len(q_tokens))
        if overlap > 0:
            return overlap * 0.7
    return 0.0


class Win32WindowManager:
    """Native Windows implementation of window listing/control, safe launching, and clipboard."""

    def _list_windows_sync(self) -> list[WindowInfo]:
        user32 = ctypes.windll.user32
        fg_hwnd = int(user32.GetForegroundWindow())
        windows: list[WindowInfo] = []

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd: int, _lparam: int) -> bool:
            info = _window_info_for_hwnd(int(hwnd), fg_hwnd)
            if info is not None:
                windows.append(info)
            return True

        user32.EnumWindows(WNDENUMPROC(callback), 0)
        return windows

    def _resolve_target_sync(self, target: str | None) -> WindowInfo | None:
        user32 = ctypes.windll.user32
        fg_hwnd = int(user32.GetForegroundWindow())
        if not target or not target.strip():
            info = _window_info_for_hwnd(fg_hwnd, fg_hwnd)
            if info is not None:
                return info
            wins = self._list_windows_sync()
            return wins[0] if wins else None

        wins = self._list_windows_sync()
        if not wins:
            return None
        ranked = sorted(
            ((_match_score(w, target), w) for w in wins),
            key=lambda pair: pair[0],
            reverse=True,
        )
        best_score, best_win = ranked[0]
        return best_win if best_score >= 0.35 else None

    def _control_window_sync(
        self, action: WindowActionType, target: str | None
    ) -> tuple[bool, str, WindowInfo | None]:
        win = self._resolve_target_sync(target)
        if win is None:
            return False, f"No matching window found for '{target or 'active window'}'.", None

        user32 = ctypes.windll.user32
        hwnd = win.hwnd

        if action == WindowActionType.MINIMIZE:
            user32.ShowWindow(hwnd, _SW_MINIMIZE)
        elif action == WindowActionType.MAXIMIZE:
            user32.ShowWindow(hwnd, _SW_MAXIMIZE)
        elif action == WindowActionType.RESTORE:
            user32.ShowWindow(hwnd, _SW_RESTORE)
        elif action == WindowActionType.CLOSE:
            user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
        elif action == WindowActionType.FOCUS:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, _SW_RESTORE)
            fg = int(user32.GetForegroundWindow())
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            attached = False
            if fg_tid and fg_tid != cur_tid:
                attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(cur_tid, fg_tid, False)
        elif action in (WindowActionType.SNAP_LEFT, WindowActionType.SNAP_RIGHT):
            wa = wintypes.RECT()
            user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(wa), 0)
            work_w = max(400, int(wa.right - wa.left))
            work_h = max(300, int(wa.bottom - wa.top))
            half_w = work_w // 2
            x = int(wa.left) if action == WindowActionType.SNAP_LEFT else int(wa.left + half_w)
            if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, _SW_RESTORE)
            user32.MoveWindow(hwnd, x, int(wa.top), half_w, work_h, True)

        fg_now = int(user32.GetForegroundWindow())
        updated = _window_info_for_hwnd(hwnd, fg_now) or win
        return True, f"{action.value} applied to '{win.title}' ({win.app_name or 'window'})", updated

    def _launch_or_open_sync(self, target: str, kind: str) -> tuple[bool, str]:
        raw = target.strip()
        if not raw:
            return False, "Target cannot be empty."

        lower = raw.lower()
        if kind == "url" or lower.startswith(("http://", "https://")):
            url = raw if lower.startswith(("http://", "https://")) else f"https://{raw}"
            webbrowser.open(url)
            return True, f"Opened URL '{url}'."

        if kind == "path" or Path(raw).expanduser().exists():
            p = Path(raw).expanduser()
            os.startfile(str(p))  # noqa: S606
            return True, f"Opened path '{p}'."

        resolved = _APP_ALIASES.get(lower, raw)
        if resolved.endswith(":"):
            os.startfile(resolved)  # noqa: S606
            return True, f"Opened Windows URI '{resolved}'."

        exe_path = shutil.which(resolved)
        if exe_path:
            subprocess.Popen([exe_path])  # noqa: S603
            return True, f"Launched '{exe_path}'."

        try:
            os.startfile(resolved)  # noqa: S606
            return True, f"Launched '{resolved}'."
        except OSError as exc:
            return False, f"Failed to launch '{raw}': {exc}"

    def _read_clipboard_sync(self) -> str:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalLock.restype = ctypes.c_void_p
        user32.GetClipboardData.restype = ctypes.c_void_p

        if not user32.OpenClipboard(0):
            raise RuntimeError("Could not open Windows clipboard.")
        try:
            if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def _write_clipboard_sync(self, text: str) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.restype = ctypes.c_void_p

        data = text + "\x00"
        byte_len = len(data.encode("utf-16-le"))
        h_mem = kernel32.GlobalAlloc(_GMEM_MOVEABLE, byte_len)
        if not h_mem:
            raise RuntimeError("GlobalAlloc failed for clipboard.")
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            raise RuntimeError("GlobalLock failed for clipboard.")
        try:
            ctypes.memmove(ptr, data.encode("utf-16-le"), byte_len)
        finally:
            kernel32.GlobalUnlock(h_mem)

        if not user32.OpenClipboard(0):
            kernel32.GlobalFree(h_mem)
            raise RuntimeError("Could not open Windows clipboard.")
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(_CF_UNICODETEXT, h_mem):
                kernel32.GlobalFree(h_mem)
                raise RuntimeError("SetClipboardData failed.")
        finally:
            user32.CloseClipboard()

    async def list_windows(self) -> list[WindowInfo]:
        return await asyncio.to_thread(self._list_windows_sync)

    async def control_window(
        self, action: WindowActionType, target: str | None = None
    ) -> tuple[bool, str, WindowInfo | None]:
        return await asyncio.to_thread(self._control_window_sync, action, target)

    async def launch_or_open(self, target: str, kind: str = "auto") -> tuple[bool, str]:
        return await asyncio.to_thread(self._launch_or_open_sync, target, kind)

    async def read_clipboard(self) -> str:
        return await asyncio.to_thread(self._read_clipboard_sync)

    async def write_clipboard(self, text: str) -> None:
        await asyncio.to_thread(self._write_clipboard_sync, text)
