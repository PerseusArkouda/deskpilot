from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
import time

from deskpilot_core.models import ActionType
from deskpilot_platform.windows.dpi import get_virtual_screen_rect

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

_EXTENDED_VKS: frozenset[int] = frozenset(
    {
        0x21,
        0x22,
        0x23,
        0x24,
        0x25,
        0x26,
        0x27,
        0x28,
        0x2C,
        0x2D,
        0x2E,
        0x5B,
        0x5C,
        0x5D,
        0xAD,
        0xAE,
        0xAF,
        0xB0,
        0xB1,
        0xB2,
        0xB3,
    }
)

_VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "pause": 0xB3,
    "pause_break": 0x13,
    "break": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "spacebar": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "arrow_left": 0x25,
    "up": 0x26,
    "arrow_up": 0x26,
    "right": 0x27,
    "arrow_right": 0x27,
    "down": 0x28,
    "arrow_down": 0x28,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "super": 0x5B,
    "cmd": 0x5B,
    "apps": 0x5D,
    "print_screen": 0x2C,
    "prtsc": 0x2C,
    "semicolon": 0xBA,
    "plus": 0xBB,
    "comma": 0xBC,
    "minus": 0xBD,
    "period": 0xBE,
    "slash": 0xBF,
    "volume_mute": 0xAD,
    "mute": 0xAD,
    "volume_down": 0xAE,
    "vol_down": 0xAE,
    "volume_up": 0xAF,
    "vol_up": 0xAF,
    "media_next": 0xB0,
    "next_track": 0xB0,
    "media_prev": 0xB1,
    "prev_track": 0xB1,
    "media_stop": 0xB2,
    "media_play_pause": 0xB3,
    "play_pause": 0xB3,
    "playpause": 0xB3,
    "play": 0xB3,
    "media_pause": 0xB3,
    "media_play": 0xB3,
}
for _i in range(1, 13):
    _VK_MAP[f"f{_i}"] = 0x70 + (_i - 1)
for _c in "abcdefghijklmnopqrstuvwxyz":
    _VK_MAP[_c] = ord(_c.upper())
for _d in "0123456789":
    _VK_MAP[_d] = ord(_d)

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


def _to_virtual_abs(x: int, y: int) -> tuple[int, int]:
    vx, vy, vw, vh = get_virtual_screen_rect()
    nx = int(round(((x - vx) * 65535) / max(1, vw - 1)))
    ny = int(round(((y - vy) * 65535) / max(1, vh - 1)))
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def _send_inputs(items: list[INPUT]) -> None:
    if not items:
        return
    arr = (INPUT * len(items))(*items)
    ctypes.windll.user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


def _mouse_move_abs(x: int, y: int) -> None:
    ax, ay = _to_virtual_abs(x, y)
    inp = INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=ax,
            dy=ay,
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=0,
        ),
    )
    _send_inputs([inp])


def _mouse_click(x: int, y: int, right: bool = False, double: bool = False) -> None:
    _mouse_move_abs(x, y)
    time.sleep(0.015)
    down_flag = MOUSEEVENTF_RIGHTDOWN if right else MOUSEEVENTF_LEFTDOWN
    up_flag = MOUSEEVENTF_RIGHTUP if right else MOUSEEVENTF_LEFTUP
    seq = [
        INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=down_flag)),
        INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=up_flag)),
    ]
    _send_inputs(seq)
    if double and not right:
        time.sleep(0.045)
        _send_inputs(seq)


def _mouse_drag(x: int, y: int, to_x: int, to_y: int, steps: int = 12) -> None:
    _mouse_move_abs(x, y)
    time.sleep(0.02)
    _send_inputs([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN))])
    time.sleep(0.03)
    for i in range(1, steps + 1):
        ix = int(round(x + (to_x - x) * (i / float(steps))))
        iy = int(round(y + (to_y - y) * (i / float(steps))))
        _mouse_move_abs(ix, iy)
        time.sleep(0.012)
    _send_inputs([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP))])


def _mouse_scroll(delta_y: int, x: int | None, y: int | None) -> None:
    if x is not None and y is not None:
        _mouse_move_abs(x, y)
        time.sleep(0.01)
    # Win32 WHEEL_DELTA is 120 per notch.
    wheel_data = ctypes.c_uint32(int(delta_y) * 120).value
    _send_inputs([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(mouseData=wheel_data, dwFlags=MOUSEEVENTF_WHEEL))])


def _type_unicode(text: str) -> None:
    events: list[INPUT] = []
    for ch in text:
        if ch == "\n":
            events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0x0D)))
            events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0x0D, dwFlags=KEYEVENTF_KEYUP)))
            continue
        code = ord(ch)
        events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE)))
        events.append(
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
            )
        )
    # Send in chunks so long strings don't overflow input buffer.
    for i in range(0, len(events), 64):
        _send_inputs(events[i : i + 64])
        time.sleep(0.008)


def resolve_vk_codes(keys: list[str]) -> list[int]:
    """Resolve key names (including '+' chords) to Win32 virtual-key codes."""
    parts: list[str] = []
    for token in keys:
        stripped = token.strip()
        if "+" in stripped and len(stripped) > 1:
            parts.extend(p for p in stripped.split("+") if p.strip())
        elif stripped:
            parts.append(stripped)

    vks: list[int] = []
    for part in parts:
        norm = part.strip().lower().replace("-", "_").replace(" ", "_")
        vk = _VK_MAP.get(norm)
        if vk is None:
            raise ValueError(f"Unknown key name: {part!r}")
        vks.append(vk)

    if not vks:
        raise ValueError("hotkey requires at least one valid key")
    return vks


def _send_hotkey(keys: list[str]) -> None:
    vks = resolve_vk_codes(keys)
    downs: list[INPUT] = []
    ups: list[INPUT] = []
    for vk in vks:
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
        ext = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
        downs.append(
            INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=ext))
        )
    for vk in reversed(vks):
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
        ext = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
        ups.append(
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=ext | KEYEVENTF_KEYUP),
            )
        )
    _send_inputs(downs)
    time.sleep(0.025)
    _send_inputs(ups)


class Win32InputExecutor:
    """DPI-aware Win32 SendInput executor supporting mouse, scroll, Unicode text, and hotkeys."""

    def _execute_sync(
        self,
        action: ActionType,
        x: int | None,
        y: int | None,
        to_x: int | None,
        to_y: int | None,
        text: str | None,
        keys: list[str] | None,
        delta_y: int,
    ) -> None:
        if action == ActionType.MOVE:
            if x is None or y is None:
                raise ValueError("move requires x and y coordinates")
            _mouse_move_abs(x, y)
        elif action == ActionType.DRAG:
            if x is None or y is None or to_x is None or to_y is None:
                raise ValueError("drag requires x, y, to_x, and to_y coordinates")
            _mouse_drag(x, y, to_x, to_y)
        elif action == ActionType.CLICK:
            if x is None or y is None:
                raise ValueError("click requires x and y coordinates")
            _mouse_click(x, y, right=False, double=False)
        elif action == ActionType.DOUBLE_CLICK:
            if x is None or y is None:
                raise ValueError("double_click requires x and y coordinates")
            _mouse_click(x, y, right=False, double=True)
        elif action == ActionType.RIGHT_CLICK:
            if x is None or y is None:
                raise ValueError("right_click requires x and y coordinates")
            _mouse_click(x, y, right=True, double=False)
        elif action == ActionType.SCROLL:
            _mouse_scroll(delta_y or -3, x, y)
        elif action == ActionType.TYPE:
            if not text:
                raise ValueError("type requires non-empty text")
            if x is not None and y is not None:
                _mouse_click(x, y)
                time.sleep(0.04)
            _type_unicode(text)
        elif action == ActionType.HOTKEY:
            if not keys:
                raise ValueError("hotkey requires at least one key")
            _send_hotkey(keys)

    async def execute(
        self,
        action: ActionType,
        x: int | None = None,
        y: int | None = None,
        to_x: int | None = None,
        to_y: int | None = None,
        text: str | None = None,
        keys: list[str] | None = None,
        delta_y: int = 0,
    ) -> None:
        await asyncio.to_thread(self._execute_sync, action, x, y, to_x, to_y, text, keys, delta_y)
