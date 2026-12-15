from __future__ import annotations

import asyncio
from pathlib import Path
import subprocess
import webbrowser

from deskpilot_core.models import WindowActionType, WindowInfo


class MacWindowManager:
    """macOS window manager using AppleScript (System Events), open, and pbcopy/pbpaste."""

    def _list_windows_sync(self) -> list[WindowInfo]:
        script = (
            'tell application "System Events"\n'
            'set frontApp to name of first application process whose frontmost is true\n'
            'set outLines to {}\n'
            'repeat with p in (every application process whose background only is false)\n'
            'set pname to name of p\n'
            'try\n'
            'set wtitle to name of front window of p\n'
            'set end of outLines to pname & "||" & wtitle & "||" & (pname is frontApp)\n'
            'end try\n'
            'end repeat\n'
            'return outLines as string\n'
            'end tell'
        )
        try:
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=1.5)
            windows: list[WindowInfo] = []
            for idx, line in enumerate(res.stdout.strip().split(", "), start=1):
                parts = line.split("||")
                if len(parts) >= 2:
                    windows.append(
                        WindowInfo(
                            hwnd=idx,
                            app_name=parts[0].strip(),
                            title=parts[1].strip(),
                            is_active=(len(parts) > 2 and parts[2].strip().lower() == "true"),
                        )
                    )
            return windows
        except Exception:
            return []

    def _control_window_sync(
        self, action: WindowActionType, target: str | None
    ) -> tuple[bool, str, WindowInfo | None]:
        app_expr = (
            f'first application process whose name contains "{target}"'
            if target
            else "first application process whose frontmost is true"
        )
        if action == WindowActionType.MINIMIZE:
            cmd = f'tell application "System Events" to set value of attribute "AXMinimized" of front window of ({app_expr}) to true'
        elif action == WindowActionType.RESTORE:
            cmd = f'tell application "System Events" to set value of attribute "AXMinimized" of front window of ({app_expr}) to false'
        elif action == WindowActionType.MAXIMIZE:
            cmd = f'tell application "System Events" to set value of attribute "AXFullScreen" of front window of ({app_expr}) to true'
        elif action == WindowActionType.FOCUS:
            cmd = f'tell application "System Events" to set frontmost of ({app_expr}) to true'
        elif action == WindowActionType.CLOSE:
            cmd = f'tell application "System Events" to click button 1 of front window of ({app_expr})'
        else:
            return False, f"Action '{action.value}' is not supported on macOS yet.", None

        res = subprocess.run(["osascript", "-e", cmd], capture_output=True, text=True, timeout=2.0)
        if res.returncode != 0:
            return False, res.stderr.strip() or "AppleScript window command failed.", None
        return True, f"{action.value} applied on macOS ({target or 'active window'})", None

    def _launch_or_open_sync(self, target: str, kind: str) -> tuple[bool, str]:
        raw = target.strip()
        if not raw:
            return False, "Target cannot be empty."
        if kind == "url" or raw.lower().startswith(("http://", "https://")):
            url = raw if raw.lower().startswith(("http://", "https://")) else f"https://{raw}"
            webbrowser.open(url)
            return True, f"Opened URL '{url}'."
        if Path(raw).expanduser().exists():
            subprocess.Popen(["open", str(Path(raw).expanduser())])
            return True, f"Opened '{raw}'."
        subprocess.Popen(["open", "-a", raw])
        return True, f"Launched app '{raw}'."

    async def list_windows(self) -> list[WindowInfo]:
        return await asyncio.to_thread(self._list_windows_sync)

    async def control_window(
        self, action: WindowActionType, target: str | None = None
    ) -> tuple[bool, str, WindowInfo | None]:
        return await asyncio.to_thread(self._control_window_sync, action, target)

    async def launch_or_open(self, target: str, kind: str = "auto") -> tuple[bool, str]:
        return await asyncio.to_thread(self._launch_or_open_sync, target, kind)

    async def read_clipboard(self) -> str:
        res = await asyncio.to_thread(
            subprocess.run, ["pbpaste"], capture_output=True, text=True, timeout=1.5
        )
        return res.stdout

    async def write_clipboard(self, text: str) -> None:
        await asyncio.to_thread(
            subprocess.run, ["pbcopy"], input=text, text=True, timeout=1.5, check=True
        )
