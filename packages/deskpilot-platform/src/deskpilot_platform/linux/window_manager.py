from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
import subprocess
import webbrowser

from deskpilot_core.models import WindowActionType, WindowInfo


class LinuxWindowManager:
    """Linux X11 window manager using wmctrl/xdotool, xdg-open, and xclip/xsel."""

    def _list_windows_sync(self) -> list[WindowInfo]:
        windows: list[WindowInfo] = []
        active_id = ""
        try:
            active_id = subprocess.check_output(["xdotool", "getactivewindow"], text=True, timeout=0.6).strip()
        except Exception:
            pass
        try:
            out = subprocess.check_output(["wmctrl", "-lp"], text=True, timeout=1.0)
            for line in out.splitlines():
                parts = line.split(None, 4)
                if len(parts) >= 5:
                    wid_hex, _, pid_s, _, title = parts
                    wid_int = int(wid_hex, 16)
                    windows.append(
                        WindowInfo(
                            hwnd=wid_int,
                            pid=int(pid_s) if pid_s.isdigit() else 0,
                            title=title,
                            is_active=(bool(active_id) and str(wid_int) == active_id),
                        )
                    )
        except Exception:
            pass
        return windows

    def _control_window_sync(
        self, action: WindowActionType, target: str | None
    ) -> tuple[bool, str, WindowInfo | None]:
        wid = ""
        try:
            if target:
                matches = subprocess.check_output(
                    ["xdotool", "search", "--name", target], text=True, timeout=1.0
                ).strip().splitlines()
                wid = matches[0] if matches else ""
            else:
                wid = subprocess.check_output(["xdotool", "getactivewindow"], text=True, timeout=1.0).strip()
        except Exception:
            wid = ""

        if not wid:
            return False, f"No matching X11 window for '{target or 'active window'}'.", None

        try:
            if action == WindowActionType.MINIMIZE:
                subprocess.run(["xdotool", "windowminimize", wid], check=True, timeout=1.0)
            elif action == WindowActionType.FOCUS:
                subprocess.run(["xdotool", "windowactivate", wid], check=True, timeout=1.0)
            elif action == WindowActionType.MAXIMIZE:
                subprocess.run(
                    ["wmctrl", "-ir", wid, "-b", "add,maximized_vert,maximized_horz"],
                    check=True,
                    timeout=1.0,
                )
            elif action == WindowActionType.RESTORE:
                subprocess.run(
                    ["wmctrl", "-ir", wid, "-b", "remove,maximized_vert,maximized_horz"],
                    check=True,
                    timeout=1.0,
                )
            elif action == WindowActionType.CLOSE:
                subprocess.run(["wmctrl", "-ic", wid], check=True, timeout=1.0)
            else:
                return False, f"Action '{action.value}' is not supported on Linux.", None
            return True, f"{action.value} applied on X11 window {wid}", None
        except Exception as exc:
            return False, f"Linux window control failed: {exc}", None

    def _launch_or_open_sync(self, target: str, kind: str) -> tuple[bool, str]:
        raw = target.strip()
        if not raw:
            return False, "Target cannot be empty."
        if kind == "url" or raw.lower().startswith(("http://", "https://")):
            url = raw if raw.lower().startswith(("http://", "https://")) else f"https://{raw}"
            webbrowser.open(url)
            return True, f"Opened URL '{url}'."
        if Path(raw).expanduser().exists():
            subprocess.Popen(["xdg-open", str(Path(raw).expanduser())])
            return True, f"Opened '{raw}'."
        exe = shutil.which(raw)
        if exe:
            subprocess.Popen([exe])
            return True, f"Launched '{exe}'."
        return False, f"Could not find executable or path '{raw}'."

    async def list_windows(self) -> list[WindowInfo]:
        return await asyncio.to_thread(self._list_windows_sync)

    async def control_window(
        self, action: WindowActionType, target: str | None = None
    ) -> tuple[bool, str, WindowInfo | None]:
        return await asyncio.to_thread(self._control_window_sync, action, target)

    async def launch_or_open(self, target: str, kind: str = "auto") -> tuple[bool, str]:
        return await asyncio.to_thread(self._launch_or_open_sync, target, kind)

    async def read_clipboard(self) -> str:
        for cmd in (["xclip", "-o", "-selection", "clipboard"], ["xsel", "-ob"]):
            if shutil.which(cmd[0]):
                res = await asyncio.to_thread(
                    subprocess.run, cmd, capture_output=True, text=True, timeout=1.5
                )
                return res.stdout
        return ""

    async def write_clipboard(self, text: str) -> None:
        for cmd in (["xclip", "-i", "-selection", "clipboard"], ["xsel", "-ib"]):
            if shutil.which(cmd[0]):
                await asyncio.to_thread(
                    subprocess.run, cmd, input=text, text=True, timeout=1.5, check=True
                )
                return
