from __future__ import annotations

from datetime import datetime, timezone
import re
import threading

from deskpilot_core.config import SafetyConfig
from deskpilot_core.models import ActionType, SafetyMode, WindowContext


class SafetyEngine:
    """Enforces Guide vs Act permissions, window/app blacklists, and an atomic kill-switch."""

    def __init__(self, config: SafetyConfig | None = None) -> None:
        self._config = config or SafetyConfig()
        self._lock = threading.RLock()
        self._killed = False
        self._kill_reason: str | None = None
        self._killed_at: datetime | None = None
        self._compiled_patterns = self._compile_patterns(self._config.blacklist_title_patterns)

    @staticmethod
    def _compile_patterns(patterns: list[str]) -> list[re.Pattern[str]]:
        compiled: list[re.Pattern[str]] = []
        for pattern in patterns:
            try:
                compiled.append(re.compile(pattern))
            except re.error:
                # Fall back to literal case-insensitive substring if user wrote invalid regex.
                compiled.append(re.compile(re.escape(pattern), re.IGNORECASE))
        return compiled

    @property
    def config(self) -> SafetyConfig:
        with self._lock:
            return self._config

    @property
    def mode(self) -> SafetyMode:
        with self._lock:
            return self._config.mode

    def set_mode(self, mode: SafetyMode) -> SafetyMode:
        with self._lock:
            self._config.mode = mode
            return mode

    def update_config(self, config: SafetyConfig) -> None:
        with self._lock:
            self._config = config
            self._compiled_patterns = self._compile_patterns(config.blacklist_title_patterns)

    @property
    def is_killed(self) -> bool:
        with self._lock:
            return self._killed

    @property
    def kill_reason(self) -> str | None:
        with self._lock:
            return self._kill_reason

    @property
    def killed_at(self) -> datetime | None:
        with self._lock:
            return self._killed_at

    def trigger_kill_switch(self, reason: str = "manual") -> None:
        with self._lock:
            self._killed = True
            self._kill_reason = reason
            self._killed_at = datetime.now(timezone.utc)

    def reset_kill_switch(self) -> None:
        with self._lock:
            self._killed = False
            self._kill_reason = None
            self._killed_at = None

    def check_window_blacklist(self, window: WindowContext) -> tuple[bool, str | None]:
        with self._lock:
            app_lower = window.app_name.lower()
            for blocked_app in self._config.blacklist_apps:
                token = blocked_app.strip().lower()
                if token and token in app_lower:
                    return True, f"Blocked app '{blocked_app}' matched '{window.app_name}'"

            for pattern in self._compiled_patterns:
                if window.title and pattern.search(window.title):
                    return True, f"Blocked window title pattern '{pattern.pattern}'"

        return False, None

    def annotate_window(self, window: WindowContext) -> WindowContext:
        blocked, reason = self.check_window_blacklist(window)
        if blocked:
            return window.model_copy(update={"is_blacklisted": True, "blacklist_reason": reason})
        return window

    def check_action_allowed(
        self, window: WindowContext, action: ActionType
    ) -> tuple[bool, str, str]:
        """Return (allowed, status_code, message)."""
        return self.check_mutation_allowed(window, action.value)

    def check_mutation_allowed(
        self, window: WindowContext | None, operation: str, confirmed: bool = False
    ) -> tuple[bool, str, str]:
        """Verify whether an OS-mutating operation is permitted under SafetyMode, kill-switch, and blacklist."""
        with self._lock:
            if self._killed:
                return (
                    False,
                    "killed",
                    f"Kill-switch is active ({self._kill_reason or 'triggered'}). Reset before acting.",
                )
            if self._config.mode == SafetyMode.GUIDE:
                return (
                    False,
                    "guide_only",
                    f"Blocked '{operation}' because Safety Mode is set to GUIDE (read-only + visual overlay).",
                )

        if window is not None:
            blocked, reason = self.check_window_blacklist(window)
            if blocked:
                return False, "blocked", reason or "Target window is blacklisted."

        if window is not None and operation == "window:close" and self._config.block_close_protected_apps and not confirmed:
            if self.is_protected_app(window):
                return (
                    False,
                    "blocked",
                    f"Blocked closing protected app '{window.app_name}'. Ask the user for confirmation, then retry control_window with confirmed=True.",
                )

        return True, "ok", "Operation permitted."

    def is_protected_app(self, window: WindowContext | None) -> bool:
        if window is None:
            return False
        app = (window.app_name or "").lower()
        title = (window.title or "").lower()
        with self._lock:
            protected = list(self._config.protected_apps)
        for entry in protected:
            needle = entry.strip().lower()
            if needle and (needle in app or needle in title):
                return True
        return False

    def check_hotkey_allowed(
        self, window: WindowContext | None, keys: list[str] | None
    ) -> tuple[bool, str, str]:
        if not keys or window is None:
            return True, "ok", "Hotkey permitted."
        with self._lock:
            block_hk = self._config.block_destructive_hotkeys
        if not block_hk or not self.is_protected_app(window):
            return True, "ok", "Hotkey permitted."
        norm = {k.strip().lower() for k in keys if k and k.strip()}
        destructive = (
            {"alt", "f4"},
            {"ctrl", "q"},
            {"ctrl", "shift", "w"},
            {"cmd", "q"},
        )
        if norm in destructive:
            combo = "+".join(keys)
            return (
                False,
                "blocked",
                f"Blocked destructive hotkey '{combo}' on protected app '{window.app_name}'. Ask the user first.",
            )
        return True, "ok", "Hotkey permitted."

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "mode": self._config.mode.value,
                "killed": self._killed,
                "kill_reason": self._kill_reason,
                "killed_at": self._killed_at.isoformat() if self._killed_at else None,
                "blacklist_apps": list(self._config.blacklist_apps),
                "blacklist_title_patterns": list(self._config.blacklist_title_patterns),
                "double_esc_window_ms": self._config.double_esc_window_ms,
                "mouse_override_px": self._config.mouse_override_px,
                "protected_apps": list(self._config.protected_apps),
                "block_close_protected_apps": self._config.block_close_protected_apps,
                "block_destructive_hotkeys": self._config.block_destructive_hotkeys,
                "custom_safety_rules": self._config.custom_safety_rules,
            }
