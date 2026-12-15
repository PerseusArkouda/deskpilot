from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from typing import Any, Callable

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import (
    CompanionMood,
    GhostCursorEvent,
    KeycapEvent,
    OverlayAnnotation,
    SafetyMode,
)

logger = logging.getLogger("deskpilot.qt_overlay")


class QtOverlayService:
    """Cross-platform 60fps per-pixel-alpha Qt6 overlay running in an isolated helper process."""

    def __init__(
        self,
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
    ) -> None:
        self._enable_overlay = enable_overlay
        self._companion_cfg = companion_config or CompanionConfig()
        self._mood = CompanionMood.IDLE
        self._status_text = "Ready"
        self._safety_mode = SafetyMode.GUIDE
        self._killed = False
        self._audio_level = 0.0

        self._on_toggle_mode: Callable[[], None] | None = None
        self._on_kill_switch: Callable[[], None] | None = None
        self._on_open_dashboard: Callable[[], None] | None = None
        self._on_hide_companion: Callable[[], None] | None = None
        self._on_clear_annotations: Callable[[], None] | None = None
        self._on_toggle_companion: Callable[[], None] | None = None
        self._on_toggle_voice: Callable[[], None] | None = None
        self._on_quit_app: Callable[[], None] | None = None

        self._proc: subprocess.Popen[str] | None = None
        self._reader: threading.Thread | None = None
        self._write_lock = threading.Lock()
        self._running = False
        self._degraded = False

    def set_companion_callbacks(
        self,
        on_toggle_mode: Callable[[], None] | None = None,
        on_kill_switch: Callable[[], None] | None = None,
        on_open_dashboard: Callable[[], None] | None = None,
        on_hide_companion: Callable[[], None] | None = None,
        on_clear_annotations: Callable[[], None] | None = None,
        on_toggle_companion: Callable[[], None] | None = None,
        on_toggle_voice: Callable[[], None] | None = None,
        on_quit_app: Callable[[], None] | None = None,
    ) -> None:
        self._on_toggle_mode = on_toggle_mode
        self._on_kill_switch = on_kill_switch
        self._on_open_dashboard = on_open_dashboard
        self._on_hide_companion = on_hide_companion
        self._on_clear_annotations = on_clear_annotations
        self._on_toggle_companion = on_toggle_companion
        self._on_toggle_voice = on_toggle_voice
        self._on_quit_app = on_quit_app

    def _helper_command(self) -> list[str]:
        if getattr(sys, "frozen", False):
            exe_path = os.path.abspath(sys.executable)
            parent = os.path.dirname(exe_path)
            if sys.platform == "win32":
                gui_candidate = os.path.join(parent, "DeskPilot.exe")
                if os.path.isfile(gui_candidate):
                    return [gui_candidate, "--overlay-helper"]
            return [exe_path, "--overlay-helper"]
        return [sys.executable, "-m", "deskpilot_platform.common.qt_overlay_process"]

    def start(self) -> None:
        if self._running or os.environ.get("DESKPILOT_HEADLESS") == "1":
            return
        if not self._enable_overlay and not self._companion_cfg.enabled:
            return

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            self._proc = subprocess.Popen(
                self._helper_command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=creationflags,
            )
            self._running = True
            self._degraded = False
            self._reader = threading.Thread(
                target=self._read_events,
                name="deskpilot-qt-overlay-events",
                daemon=True,
            )
            self._reader.start()
            self._send(
                {
                    "cmd": "set_config",
                    "enable_overlay": self._enable_overlay,
                    "config": self._companion_cfg.model_dump(mode="json"),
                }
            )
            self._send(
                {
                    "cmd": "set_state",
                    "mood": self._mood.value,
                    "status_text": self._status_text,
                    "safety_mode": self._safety_mode.value,
                    "killed": self._killed,
                    "audio_level": round(max(0.0, min(1.0, float(self._audio_level))), 3),
                }
            )
        except Exception as exc:
            self._degraded = True
            self._running = False
            logger.warning("Qt overlay helper could not start: %s", exc)

    def stop(self) -> None:
        self._running = False
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            with self._write_lock:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                    proc.stdin.flush()
                    proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._reader and self._reader.is_alive():
            self._reader.join(timeout=1.0)
        self._reader = None

    def show_annotation(self, annotation: OverlayAnnotation) -> None:
        self.show_annotations([annotation])

    def show_annotations(self, annotations: list[OverlayAnnotation]) -> None:
        if self._degraded or not self._enable_overlay or not annotations:
            return
        if not self._running:
            self.start()
        self._send(
            {
                "cmd": "show_annotations",
                "annotations": [ann.model_dump(mode="json") for ann in annotations],
            }
        )

    def clear_annotations(self, annotation_id: str | None = None) -> None:
        if not self._running or self._degraded:
            return
        self._send({"cmd": "clear_annotations", "annotation_id": annotation_id})

    def show_cursor_action(self, event: GhostCursorEvent) -> None:
        if self._degraded or not self._enable_overlay or not self._companion_cfg.show_ghost_cursor:
            return
        if not self._running:
            self.start()
        self._send({"cmd": "cursor", "event": event.model_dump(mode="json")})

    def show_keycap(self, event: KeycapEvent) -> None:
        if self._degraded or not self._enable_overlay or not self._companion_cfg.show_keycap_hud:
            return
        if not self._running:
            self.start()
        self._send({"cmd": "keycap", "event": event.model_dump(mode="json")})

    def set_companion_config(self, config: CompanionConfig) -> None:
        self._companion_cfg = config
        if config.enabled and not self._running and os.environ.get("DESKPILOT_HEADLESS") != "1":
            self.start()
        if self._running and not self._degraded:
            self._send(
                {
                    "cmd": "set_config",
                    "enable_overlay": self._enable_overlay,
                    "config": config.model_dump(mode="json"),
                }
            )

    def set_companion_state(
        self,
        mood: CompanionMood,
        status_text: str = "",
        safety_mode: SafetyMode = SafetyMode.GUIDE,
        killed: bool = False,
        audio_level: float = 0.0,
    ) -> None:
        self._mood = mood
        if status_text:
            self._status_text = status_text
        self._safety_mode = safety_mode
        self._killed = killed
        self._audio_level = max(0.0, min(1.0, float(audio_level)))
        if self._running and not self._degraded:
            self._send(
                {
                    "cmd": "set_state",
                    "mood": mood.value,
                    "status_text": self._status_text,
                    "safety_mode": safety_mode.value,
                    "killed": killed,
                    "audio_level": round(self._audio_level, 3),
                }
            )

    def _send(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None or not proc.stdin:
            return
        try:
            line = json.dumps(payload, separators=(",", ":")) + "\n"
            with self._write_lock:
                proc.stdin.write(line)
                proc.stdin.flush()
        except Exception as exc:
            logger.debug("Qt overlay write failed: %s", exc)

    def _read_events(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                ev = msg.get("event")
                if ev == "toggle_mode" and self._on_toggle_mode:
                    self._on_toggle_mode()
                elif ev == "kill_switch" and self._on_kill_switch:
                    self._on_kill_switch()
                elif ev == "open_dashboard" and self._on_open_dashboard:
                    self._on_open_dashboard()
                elif ev == "clear_annotations" and self._on_clear_annotations:
                    self._on_clear_annotations()
                elif ev == "hide_companion" and self._on_hide_companion:
                    self._on_hide_companion()
                elif ev == "toggle_companion" and self._on_toggle_companion:
                    self._on_toggle_companion()
                elif ev == "toggle_voice" and self._on_toggle_voice:
                    self._on_toggle_voice()
                elif ev == "quit_app" and self._on_quit_app:
                    self._on_quit_app()
        except Exception:
            pass
