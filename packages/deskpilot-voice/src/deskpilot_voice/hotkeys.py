from __future__ import annotations

import logging
import os
import threading
from typing import Any, Callable

logger = logging.getLogger("deskpilot.voice.hotkeys")

_MODIFIER_ALIASES = {
    "alt": "alt",
    "alt_l": "alt",
    "alt_r": "alt",
    "alt_gr": "alt",
    "option": "alt",
    "ctrl": "ctrl",
    "control": "ctrl",
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "shift": "shift",
    "shift_l": "shift",
    "shift_r": "shift",
    "cmd": "cmd",
    "super": "cmd",
    "win": "cmd",
}


def parse_hotkey_combo(hotkey: str) -> tuple[frozenset[str], str]:
    """Parse a Push-to-Talk hotkey string like 'alt+space' into (modifiers, trigger_key)."""
    parts = [p.strip().lower() for p in (hotkey or "alt+space").split("+") if p.strip()]
    mods: set[str] = set()
    trigger = "space"
    for part in parts:
        if part in _MODIFIER_ALIASES:
            mods.add(_MODIFIER_ALIASES[part])
        else:
            trigger = part
    return frozenset(mods), trigger


def _normalize_pynput_key(key: Any) -> str:
    name = getattr(key, "name", None)
    if name:
        norm = str(name).lower()
        return _MODIFIER_ALIASES.get(norm, norm)
    char = getattr(key, "char", None)
    if char:
        return str(char).lower()
    vk = getattr(key, "vk", None)
    if vk == 32:
        return "space"
    return str(key).lower()


class PushToTalkMonitor:
    """Global non-blocking Push-to-Talk hotkey listener using pynput (graceful on headless)."""

    def __init__(
        self,
        hotkey: str = "alt+space",
        on_press: Callable[[], None] | None = None,
        on_release: Callable[[], None] | None = None,
    ) -> None:
        self._mods, self._trigger = parse_hotkey_combo(hotkey)
        self._on_press = on_press
        self._on_release = on_release
        self._pressed: set[str] = set()
        self._active = False
        self._lock = threading.Lock()
        self._listener: Any = None

    def update_hotkey(self, hotkey: str) -> None:
        with self._lock:
            self._mods, self._trigger = parse_hotkey_combo(hotkey)
            self._pressed.clear()
            self._active = False

    def start(self) -> bool:
        if self._listener is not None or os.environ.get("DESKPILOT_HEADLESS") == "1":
            return False
        try:
            from pynput import keyboard
        except Exception as exc:
            logger.debug("pynput unavailable for Push-to-Talk: %s", exc)
            return False

        def _handle_press(key: Any) -> None:
            tok = _normalize_pynput_key(key)
            fire = False
            with self._lock:
                self._pressed.add(tok)
                if (
                    not self._active
                    and tok == self._trigger
                    and self._mods.issubset(self._pressed)
                ):
                    self._active = True
                    fire = True
            if fire and self._on_press:
                try:
                    self._on_press()
                except Exception:
                    pass

        def _handle_release(key: Any) -> None:
            tok = _normalize_pynput_key(key)
            fire = False
            with self._lock:
                self._pressed.discard(tok)
                if self._active and (tok == self._trigger or tok in self._mods):
                    self._active = False
                    fire = True
            if fire and self._on_release:
                try:
                    self._on_release()
                except Exception:
                    pass

        try:
            self._listener = keyboard.Listener(on_press=_handle_press, on_release=_handle_release)
            self._listener.start()
            return True
        except Exception as exc:
            logger.debug("Failed to start Push-to-Talk listener: %s", exc)
            self._listener = None
            return False

    def stop(self) -> None:
        listener = self._listener
        self._listener = None
        with self._lock:
            self._pressed.clear()
            self._active = False
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
