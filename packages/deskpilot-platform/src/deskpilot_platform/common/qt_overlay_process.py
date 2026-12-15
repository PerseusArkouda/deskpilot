from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

_THEME_PALETTES: dict[str, tuple[str, str]] = {
    "cyan": ("#22d3ee", "#0ea5e9"),
    "violet": ("#c084fc", "#8b5cf6"),
    "emerald": ("#34d399", "#10b981"),
    "amber": ("#fbbf24", "#f59e0b"),
    "rose": ("#fb7185", "#f43f5e"),
}

_MOOD_COLORS: dict[str, tuple[str, str]] = {
    "idle": ("#10b981", "#0f172a"),
    "listening": ("#22d3ee", "#083344"),
    "scanning": ("#06b6d4", "#082f49"),
    "thinking": ("#a855f7", "#2e1065"),
    "speaking": ("#c084fc", "#2e1065"),
    "guiding": ("#10b981", "#064e3b"),
    "acting": ("#38bdf8", "#0c4a6e"),
    "blocked": ("#f59e0b", "#451a03"),
    "killed": ("#ef4444", "#450a0a"),
}

_FRIENDLY_KEY_LABELS: dict[str, str] = {
    "media_play_pause": "⏯ Play/Pause",
    "play_pause": "⏯ Play/Pause",
    "playpause": "⏯ Play/Pause",
    "pause": "⏯ Pause",
    "play": "⏯ Play",
    "media_pause": "⏸ Pause",
    "media_play": "▶ Play",
    "media_next": "⏭ Next",
    "next_track": "⏭ Next",
    "media_prev": "⏮ Prev",
    "prev_track": "⏮ Prev",
    "media_stop": "⏹ Stop",
    "volume_up": "🔊 Vol+",
    "vol_up": "🔊 Vol+",
    "volume_down": "🔉 Vol-",
    "vol_down": "🔉 Vol-",
    "volume_mute": "🔇 Mute",
    "mute": "🔇 Mute",
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "super": "Super",
    "cmd": "⌘",
    "enter": "↵ Enter",
    "return": "↵ Enter",
    "esc": "Esc",
    "escape": "Esc",
    "tab": "⇥ Tab",
    "space": "␣ Space",
    "spacebar": "␣ Space",
    "backspace": "⌫ Backspace",
    "delete": "Del",
    "del": "Del",
    "up": "↑",
    "arrow_up": "↑",
    "down": "↓",
    "arrow_down": "↓",
    "left": "←",
    "arrow_left": "←",
    "right": "→",
    "arrow_right": "→",
    "pageup": "PgUp",
    "pagedown": "PgDn",
    "home": "Home",
    "end": "End",
}


def _emit_event(event_name: str) -> None:
    try:
        sys.stdout.write(json.dumps({"event": event_name}, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def _apply_win32_exstyle(widget: QWidget, click_through: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        hwnd = int(widget.winId())
        if not hwnd:
            return
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    except Exception:
        pass


def _color_from_hex(raw: str, alpha: int = 255, fallback: str = "#22d3ee") -> QColor:
    c = QColor(raw) if raw else QColor(fallback)
    if not c.isValid():
        c = QColor(fallback)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def _format_key_label(raw: str) -> str:
    norm = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if norm in _FRIENDLY_KEY_LABELS:
        return _FRIENDLY_KEY_LABELS[norm]
    if len(raw.strip()) == 1:
        return raw.strip().upper()
    return raw.strip().title()


@dataclass
class ActiveAnnotation:
    data: dict[str, Any]
    created_at: float
    expires_at: float | None  # None when duration_ms <= 0


@dataclass
class RippleEffect:
    x: float
    y: float
    action: str
    color: str
    created_at: float
    duration_s: float = 0.65


@dataclass
class KeycapHUDState:
    keys: list[str]
    text: str
    created_at: float
    expires_at: float


class CompanionOrbWindow(QWidget):
    """Always-visible morphing glass Orb with custom name, theme, optional PNG avatar & live status."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

        self._config: dict[str, Any] = {
            "enabled": True,
            "corner": "bottom-right",
            "size": 56,
            "opacity": 0.92,
            "show_status_bubble": True,
            "label": "DeskPilot",
            "theme": "cyan",
            "avatar_path": "",
        }
        self._mood = "idle"
        self._status_text = "Ready"
        self._safety_mode = "guide"
        self._killed = False
        self._audio_level = 0.0
        self._audio_level_smooth = 0.0

        self._hovered = False
        self._drag_offset: QPointF | None = None
        self._press_global_pos: QPointF | None = None
        self._user_moved = False
        self._expand_progress = 0.0
        self._phase = 0.0
        self._last_tick = time.monotonic()

        self._avatar_path_cached = ""
        self._avatar_pixmap: QPixmap | None = None

        self.setFixedSize(330, 88)
        self._place_in_corner()

    def _screen_rect(self) -> QRectF:
        scr = QGuiApplication.primaryScreen()
        if scr is None:
            return QRectF(0, 0, 1920, 1080)
        return QRectF(scr.availableGeometry())

    def _place_in_corner(self) -> None:
        rect = self._screen_rect()
        corner = str(self._config.get("corner", "bottom-right"))
        margin = 18
        w, h = self.width(), self.height()
        x = rect.right() - w - margin if "right" in corner else rect.left() + margin
        y = rect.bottom() - h - margin if "bottom" in corner else rect.top() + margin
        self.move(int(x), int(y))

    def _load_avatar(self, path_str: str) -> None:
        cleaned = (path_str or "").strip()
        if cleaned == self._avatar_path_cached:
            return
        self._avatar_path_cached = cleaned
        self._avatar_pixmap = None
        if cleaned and os.path.isfile(cleaned):
            pix = QPixmap(cleaned)
            if not pix.isNull():
                self._avatar_pixmap = pix

    def apply_config(self, cfg: dict[str, Any]) -> None:
        old_corner = self._config.get("corner")
        self._config.update(cfg)
        self._load_avatar(str(self._config.get("avatar_path", "")))
        if self._config.get("corner") != old_corner and not self._user_moved:
            self._place_in_corner()
        if self._config.get("enabled", True):
            if not self.isVisible():
                self.show()
                _apply_win32_exstyle(self, click_through=False)
        else:
            self.hide()
        self.update()

    def apply_state(
        self,
        mood: str,
        status_text: str,
        safety_mode: str,
        killed: bool,
        audio_level: float = 0.0,
    ) -> None:
        self._mood = mood or "idle"
        if status_text:
            self._status_text = status_text
        self._safety_mode = safety_mode or "guide"
        self._killed = bool(killed)
        self._audio_level = max(0.0, min(1.0, float(audio_level)))
        self.update()

    def step_animation(self, dt: float) -> bool:
        if not self.isVisible():
            return False
        self._phase += dt * (2.6 if self._mood != "idle" else 1.3)
        level_target = self._audio_level if self._mood in {"listening", "speaking"} else 0.0
        self._audio_level_smooth += (level_target - self._audio_level_smooth) * min(1.0, dt * 14.0)
        # Collapse completely to a pure circular Orb when idle unless hovered or active.
        target = 1.0 if (self._hovered or self._mood != "idle" or self._killed) else 0.0
        if not self._config.get("show_status_bubble", True) and not self._hovered and self._killed is False:
            target = 0.0
        speed = 7.0
        diff = target - self._expand_progress
        if abs(diff) > 0.005:
            self._expand_progress += diff * min(1.0, dt * speed)
        else:
            self._expand_progress = target
        self.update()
        return True

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        _apply_win32_exstyle(self, click_through=False)

    def enterEvent(self, event: Any) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global_pos = event.globalPosition()
            self._drag_offset = event.globalPosition() - QPointF(self.pos())
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = (event.globalPosition() - self._drag_offset).toPoint()
            self.move(target)
            self._user_moved = True
            event.accept()

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._press_global_pos is not None:
                delta = event.globalPosition() - self._press_global_pos
                if math.hypot(delta.x(), delta.y()) < 5.0:
                    _emit_event("toggle_voice")
            self._press_global_pos = None
            self._drag_offset = None
            event.accept()

    def mouseDoubleClickEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            _emit_event("kill_switch")
            event.accept()

    def _show_context_menu(self, global_pos: Any) -> None:
        menu = QMenu()
        menu.setStyleSheet(
            "QMenu { background-color: #0f172a; color: #e2e8f0; border: 1px solid #334155; "
            "border-radius: 8px; padding: 4px; font-size: 12px; }"
            "QMenu::item { padding: 6px 14px; border-radius: 5px; }"
            "QMenu::item:selected { background-color: #1e293b; color: #38bdf8; }"
        )
        mode_target = "Guide" if self._safety_mode == "act" else "Act"
        menu.addAction("Toggle Voice Listening", lambda: _emit_event("toggle_voice"))
        menu.addAction(f"Switch to {mode_target} Mode", lambda: _emit_event("toggle_mode"))
        menu.addAction("Clear Screen Drawings", lambda: _emit_event("clear_annotations"))
        menu.addAction("Open Web Cockpit", lambda: _emit_event("open_dashboard"))
        menu.addSeparator()
        stop_label = "Reset Kill-Switch" if self._killed else "Emergency Stop (Kill-Switch)"
        menu.addAction(stop_label, lambda: _emit_event("kill_switch"))
        menu.addAction("Hide Companion", lambda: _emit_event("hide_companion"))
        menu.exec(global_pos)

    def paintEvent(self, event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        opacity = float(self._config.get("opacity", 0.92))
        p.setOpacity(max(0.25, min(1.0, opacity)))

        theme_name = str(self._config.get("theme", "cyan"))
        theme_primary, theme_secondary = _THEME_PALETTES.get(theme_name, _THEME_PALETTES["cyan"])
        mood_ring, mood_core = _MOOD_COLORS.get(self._mood, _MOOD_COLORS["idle"])
        accent_hex = theme_primary if self._mood == "idle" else mood_ring

        orb_d = max(42.0, min(72.0, float(self._config.get("size", 56))))
        margin_y = (self.height() - orb_d) / 2.0
        right_align = "right" in str(self._config.get("corner", "bottom-right"))

        # Measure pill text
        name_text = (str(self._config.get("label", "DeskPilot")) or "DeskPilot").strip()[:22]
        mode_tag = "STOP" if self._killed else ("ACT" if self._safety_mode == "act" else "GUIDE")
        status_line = (self._status_text or "Ready").strip()[:34]

        name_font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        badge_font = QFont("Segoe UI", 7, QFont.Weight.Bold)
        status_font = QFont("Segoe UI", 9)

        fm_name = QFontMetrics(name_font)
        fm_status = QFontMetrics(status_font)
        text_w = max(fm_name.horizontalAdvance(name_text) + 52, fm_status.horizontalAdvance(status_line) + 12)
        full_pill_w = min(float(self.width()) - 14.0, orb_d + 22.0 + text_w)
        pill_w = orb_d + 8.0 + (full_pill_w - orb_d - 8.0) * self._expand_progress
        pill_h = orb_d + 8.0
        pill_y = (self.height() - pill_h) / 2.0
        pill_x = (self.width() - pill_w - 6.0) if right_align else 6.0

        # Outer breathing glow when expanded or active
        breath = 0.5 + 0.5 * math.sin(self._phase * 1.4)
        glow_rect = QRectF(pill_x - 3, pill_y - 3, pill_w + 6, pill_h + 6)
        glow_col = _color_from_hex(accent_hex, int(45 + 45 * breath))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow_col)
        p.drawRoundedRect(glow_rect, pill_h / 2.0 + 3, pill_h / 2.0 + 3)

        # Frosted glass pill container
        pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)
        bg_grad = QLinearGradient(pill_rect.topLeft(), pill_rect.bottomRight())
        bg_grad.setColorAt(0.0, QColor(12, 19, 36, 236))
        bg_grad.setColorAt(1.0, QColor(20, 29, 52, 232))
        p.setBrush(bg_grad)
        p.setPen(QPen(_color_from_hex(accent_hex, 185), 1.4))
        p.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)

        # Orb center inside pill (anchored right or left depending on corner)
        orb_cx = (pill_rect.right() - orb_d / 2.0 - 4.0) if right_align else (pill_rect.left() + orb_d / 2.0 + 4.0)
        orb_cy = self.height() / 2.0
        orb_r = orb_d / 2.0 - 2.0

        # Draw text content clipped smoothly inside pill (hidden until expanded past 45%)
        if self._expand_progress > 0.45:
            p.save()
            text_area = (
                QRectF(pill_rect.left() + 14.0, pill_rect.top() + 4.0, pill_rect.width() - orb_d - 18.0, pill_h - 8.0)
                if right_align
                else QRectF(orb_cx + orb_r + 12.0, pill_rect.top() + 4.0, pill_rect.width() - orb_d - 18.0, pill_h - 8.0)
            )
            p.setClipRect(text_area)
            p.setOpacity(max(0.0, min(1.0, (self._expand_progress - 0.45) / 0.55)) * opacity)

            # Row 1: Companion Name + Mode pill
            p.setFont(name_font)
            p.setPen(QColor("#f8fafc"))
            name_rect = QRectF(text_area.left(), text_area.top() + 3.0, text_area.width() - 48.0, 20.0)
            p.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name_text)

            badge_color = "#ef4444" if self._killed else ("#38bdf8" if self._safety_mode == "act" else "#10b981")
            badge_w = 40.0
            badge_rect = QRectF(text_area.right() - badge_w - 2.0, text_area.top() + 5.0, badge_w, 16.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_color_from_hex(badge_color, 52))
            p.drawRoundedRect(badge_rect, 8.0, 8.0)
            p.setPen(QPen(_color_from_hex(badge_color, 190), 1.0))
            p.drawRoundedRect(badge_rect, 8.0, 8.0)
            p.setFont(badge_font)
            p.setPen(_color_from_hex(badge_color, 255))
            p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, mode_tag)

            # Row 2: Live status line
            p.setFont(status_font)
            p.setPen(QColor("#cbd5e1"))
            status_rect = QRectF(text_area.left(), text_area.top() + 24.0, text_area.width(), 20.0)
            elided = fm_status.elidedText(status_line, Qt.TextElideMode.ElideRight, int(text_area.width()))
            p.drawText(status_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
            p.restore()

        # Draw Orb (Custom Avatar PNG or Procedural Glass Orb)
        self._paint_orb_avatar(p, orb_cx, orb_cy, orb_r, accent_hex, theme_secondary, mood_core, breath)

    def _paint_orb_avatar(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        accent_hex: str,
        secondary_hex: str,
        core_hex: str,
        breath: float,
    ) -> None:
        orb_rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)

        # Animated orbital halo / reactive voice waveform rings
        ring_pen = QPen(_color_from_hex(accent_hex, 235), 2.4)
        ring_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(ring_pen)
        if self._mood in {"listening", "speaking"}:
            amp = max(0.18, self._audio_level_smooth)
            for ring_idx in range(2):
                wave = 0.5 + 0.5 * math.sin(self._phase * (4.2 if self._mood == "speaking" else 3.2) - ring_idx * 1.4)
                pad = 2.5 + ring_idx * 4.5 + amp * 6.5 * wave
                ring_alpha = int(max(55, min(245, (210 - ring_idx * 75) * (0.45 + 0.55 * amp))))
                p.setPen(QPen(_color_from_hex(accent_hex, ring_alpha), 2.2 - ring_idx * 0.5))
                p.drawEllipse(orb_rect.adjusted(-pad, -pad, pad, pad))
        elif self._mood in {"scanning", "thinking", "acting"}:
            start_deg = (self._phase * 155.0) % 360.0
            span = 115.0 if self._mood != "thinking" else 85.0
            p.drawArc(orb_rect.adjusted(-2.0, -2.0, 2.0, 2.0), int(start_deg * 16), int(span * 16))
            if self._mood == "thinking":
                p.setPen(QPen(_color_from_hex(secondary_hex, 210), 2.0))
                p.drawArc(
                    orb_rect.adjusted(-2.0, -2.0, 2.0, 2.0),
                    int(((start_deg + 180.0) % 360.0) * 16),
                    int(85.0 * 16),
                )
        else:
            p.setPen(QPen(_color_from_hex(accent_hex, int(145 + 75 * breath)), 1.8))
            p.drawEllipse(orb_rect.adjusted(-1.5, -1.5, 1.5, 1.5))

        if self._avatar_pixmap is not None and not self._avatar_pixmap.isNull():
            p.save()
            clip = QPainterPath()
            clip.addEllipse(orb_rect)
            p.setClipPath(clip)
            scale_pulse = 1.0 + 0.03 * breath
            draw_r = r * scale_pulse
            target_rect = QRectF(cx - draw_r, cy - draw_r, draw_r * 2.0, draw_r * 2.0)
            p.drawPixmap(target_rect.toRect(), self._avatar_pixmap)
            p.restore()
            dot_col = "#ef4444" if self._killed else ("#fde047" if self._safety_mode == "act" else "#10b981")
            dot_x = cx + r * 0.68
            dot_y = cy + r * 0.68
            p.setPen(QPen(QColor(8, 15, 32, 240), 1.8))
            p.setBrush(_color_from_hex(dot_col, 255))
            p.drawEllipse(QPointF(dot_x, dot_y), 4.5, 4.5)
            return

        # Multi-layered procedural glass orb
        rad = QRadialGradient(QPointF(cx - r * 0.28, cy - r * 0.30), r * 1.3)
        rad.setColorAt(0.0, _color_from_hex(accent_hex, 240))
        rad.setColorAt(0.45, _color_from_hex(secondary_hex, 210))
        rad.setColorAt(1.0, _color_from_hex(core_hex, 245))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(rad)
        p.drawEllipse(orb_rect)

        # Rotating subtle iridescent swirl
        con = QConicalGradient(QPointF(cx, cy), (self._phase * 60.0) % 360.0)
        con.setColorAt(0.0, _color_from_hex(accent_hex, 90))
        con.setColorAt(0.5, QColor(255, 255, 255, 20))
        con.setColorAt(1.0, _color_from_hex(accent_hex, 90))
        p.setBrush(con)
        p.drawEllipse(orb_rect.adjusted(3.0, 3.0, -3.0, -3.0))

        # Inner bright core + expressive companion eyes / icon
        inner_r = r * (0.44 + 0.05 * breath)
        p.setBrush(QColor(8, 15, 32, 165))
        p.drawEllipse(QPointF(cx, cy), inner_r + 2.0, inner_r + 2.0)

        if self._killed:
            # Crisp X for stopped/killed
            p.setPen(QPen(QColor("#fca5a5"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            d = r * 0.22
            p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            p.drawLine(QPointF(cx - d, cy + d), QPointF(cx + d, cy - d))
        else:
            eye_dx = r * 0.21
            eye_dy = math.sin(self._phase * 1.8) * 1.1
            eye_h = 1.6 if self._mood == "thinking" else r * 0.16
            eye_w = r * 0.11
            left_eye = QRectF(cx - eye_dx - eye_w / 2, cy - eye_h / 2 + eye_dy, eye_w, eye_h)
            right_eye = QRectF(cx + eye_dx - eye_w / 2, cy - eye_h / 2 + eye_dy, eye_w, eye_h)
            if self._safety_mode == "act":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(250, 204, 21, 95))
                p.drawEllipse(left_eye.center(), eye_w * 1.35, max(eye_h, eye_w) * 1.1)
                p.drawEllipse(right_eye.center(), eye_w * 1.35, max(eye_h, eye_w) * 1.1)
                p.setBrush(QColor("#fde047"))
            else:
                p.setBrush(QColor("#f8fafc"))
            p.drawRoundedRect(left_eye, 2, 2)
            p.drawRoundedRect(right_eye, 2, 2)

        # Top glass specular reflection
        spec = QLinearGradient(QPointF(cx, cy - r), QPointF(cx, cy))
        spec.setColorAt(0.0, QColor(255, 255, 255, 115))
        spec.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(spec)
        p.drawEllipse(QRectF(cx - r * 0.62, cy - r * 0.86, r * 1.24, r * 0.56))


class ScreenCanvasWindow(QWidget):
    """Full-screen click-through transparent canvas rendering Ghost Cursor, Keycaps, and AR Whiteboard."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._companion_label = "DeskPilot"
        self._theme_hex = "#22d3ee"

        self._annotations: list[ActiveAnnotation] = []
        self._ripples: list[RippleEffect] = []
        self._keycap: KeycapHUDState | None = None

        # Ghost Cursor kinematic state (physical coordinates)
        self._cursor_visible = False
        self._cursor_from: tuple[float, float] = (960.0, 540.0)
        self._cursor_to: tuple[float, float] = (960.0, 540.0)
        self._cursor_pos: tuple[float, float] = (960.0, 540.0)
        self._cursor_move_start = 0.0
        self._cursor_move_dur = 0.24
        self._cursor_last_active = 0.0
        self._cursor_trail: list[tuple[float, float, float]] = []
        self._drag_line: tuple[float, float, float, float, float] | None = None
        self._scroll_hint: tuple[float, float, int, float] | None = None

        self._sync_virtual_geometry()

    def _sync_virtual_geometry(self) -> None:
        scr = QGuiApplication.primaryScreen()
        vrect = scr.virtualGeometry() if scr else QRectF(0, 0, 1920, 1080).toRect()
        self.setGeometry(vrect)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        _apply_win32_exstyle(self, click_through=True)

    def set_appearance(self, label: str, theme: str) -> None:
        self._companion_label = (label or "DeskPilot").strip()[:20] or "DeskPilot"
        self._theme_hex = _THEME_PALETTES.get(theme, _THEME_PALETTES["cyan"])[0]

    def add_annotations(self, items: list[dict[str, Any]]) -> None:
        now = time.monotonic()
        for raw in items:
            ann_id = str(raw.get("id") or "")
            if ann_id:
                self._annotations = [a for a in self._annotations if a.data.get("id") != ann_id]
            dur_ms = int(raw.get("duration_ms", 4500))
            expires = None if dur_ms <= 0 else now + (dur_ms / 1000.0)
            self._annotations.append(ActiveAnnotation(data=raw, created_at=now, expires_at=expires))
        self._ensure_active()

    def clear_annotations(self, annotation_id: str | None = None) -> None:
        if annotation_id:
            self._annotations = [a for a in self._annotations if a.data.get("id") != annotation_id]
        else:
            self._annotations.clear()
        self.update()

    def trigger_cursor(self, ev: dict[str, Any]) -> None:
        now = time.monotonic()
        tx = float(ev.get("x", 0))
        ty = float(ev.get("y", 0))
        action = str(ev.get("action", "move"))
        to_x = ev.get("to_x")
        to_y = ev.get("to_y")
        delta_y = int(ev.get("delta_y", 0) or 0)

        if not self._cursor_visible or (now - self._cursor_last_active) > 3.5:
            # Start glide from a natural offset if cursor had disappeared
            self._cursor_from = (max(0.0, tx - 90.0), max(0.0, ty - 70.0))
            self._cursor_pos = self._cursor_from
        else:
            self._cursor_from = self._cursor_pos

        if action == "drag" and to_x is not None and to_y is not None:
            self._cursor_to = (float(to_x), float(to_y))
            self._drag_line = (tx, ty, float(to_x), float(to_y), now + 1.2)
            self._cursor_move_dur = 0.34
        else:
            self._cursor_to = (tx, ty)
            self._cursor_move_dur = 0.22

        self._cursor_visible = True
        self._cursor_move_start = now
        self._cursor_last_active = now

        if action in {"click", "double_click", "right_click"}:
            col = "#c084fc" if action == "right_click" else self._theme_hex
            self._ripples.append(RippleEffect(x=tx, y=ty, action=action, color=col, created_at=now))
        elif action == "scroll":
            self._scroll_hint = (tx, ty, delta_y, now + 0.9)

        self._ensure_active()

    def trigger_keycap(self, ev: dict[str, Any]) -> None:
        now = time.monotonic()
        dur_ms = max(400, int(ev.get("duration_ms", 1500)))
        keys = [str(k) for k in (ev.get("keys") or []) if str(k).strip()]
        text = str(ev.get("text") or "")
        if not keys and not text:
            return
        self._keycap = KeycapHUDState(
            keys=keys,
            text=text,
            created_at=now,
            expires_at=now + (dur_ms / 1000.0),
        )
        self._ensure_active()

    def _ensure_active(self) -> None:
        self._sync_virtual_geometry()
        if not self.isVisible():
            self.show()
            _apply_win32_exstyle(self, click_through=True)
        self.update()

    def step_animation(self, now: float) -> bool:
        self._annotations = [
            a for a in self._annotations if a.expires_at is None or a.expires_at > now
        ]
        self._ripples = [r for r in self._ripples if (now - r.created_at) < r.duration_s]
        if self._keycap is not None and now >= self._keycap.expires_at:
            self._keycap = None
        if self._drag_line is not None and now >= self._drag_line[4]:
            self._drag_line = None
        if self._scroll_hint is not None and now >= self._scroll_hint[3]:
            self._scroll_hint = None

        if self._cursor_visible:
            t = (now - self._cursor_move_start) / max(0.05, self._cursor_move_dur)
            if t < 1.0:
                ease = 1.0 - (1.0 - t) ** 3
                cx = self._cursor_from[0] + (self._cursor_to[0] - self._cursor_from[0]) * ease
                cy = self._cursor_from[1] + (self._cursor_to[1] - self._cursor_from[1]) * ease
                self._cursor_pos = (cx, cy)
                self._cursor_trail.append((cx, cy, now))
            else:
                self._cursor_pos = self._cursor_to
            self._cursor_trail = [(x, y, ts) for (x, y, ts) in self._cursor_trail if (now - ts) < 0.28]
            if (now - self._cursor_last_active) > 2.2:
                self._cursor_visible = False
                self._cursor_trail.clear()

        active = bool(
            self._annotations
            or self._ripples
            or self._keycap is not None
            or self._cursor_visible
            or self._drag_line is not None
            or self._scroll_hint is not None
        )
        if active:
            self.update()
        elif self.isVisible():
            self.hide()
        return active

    def _phys_to_local(self, px: float, py: float) -> tuple[QPointF, float]:
        screens = QGuiApplication.screens()
        for scr in screens:
            geo = scr.geometry()
            dpr = scr.devicePixelRatio() or 1.0
            px0 = geo.x() * dpr
            py0 = geo.y() * dpr
            px1 = px0 + geo.width() * dpr
            py1 = py0 + geo.height() * dpr
            if px0 <= px <= px1 and py0 <= py <= py1:
                lx = geo.x() + (px - px0) / dpr
                ly = geo.y() + (py - py0) / dpr
                return QPointF(self.mapFromGlobal(QPointF(lx, ly).toPoint())), float(dpr)
        primary = QGuiApplication.primaryScreen()
        dpr = (primary.devicePixelRatio() if primary else 1.0) or 1.0
        return QPointF(self.mapFromGlobal(QPointF(px / dpr, py / dpr).toPoint())), float(dpr)

    def paintEvent(self, event: Any) -> None:
        now = time.monotonic()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # 1. Spotlights first (background scrim with bright cutouts)
        for item in self._annotations:
            if item.data.get("style") == "spotlight":
                self._paint_spotlight(p, item, now)

        # 2. All other AR whiteboard annotations
        for item in self._annotations:
            if item.data.get("style") != "spotlight":
                self._paint_annotation(p, item, now)

        # 3. Drag path & scroll indicator & click ripples
        self._paint_cursor_effects(p, now)

        # 4. Ghost cursor + Figma-style companion badge
        if self._cursor_visible:
            self._paint_ghost_cursor(p, now)

        # 5. Live Keycap / Typing HUD
        if self._keycap is not None:
            self._paint_keycap_hud(p, self._keycap, now)

    def _fade_factor(self, item: ActiveAnnotation, now: float) -> float:
        fade_in = min(1.0, max(0.0, (now - item.created_at) / 0.16))
        if item.expires_at is None:
            return fade_in
        rem = item.expires_at - now
        if rem <= 0:
            return 0.0
        fade_out = min(1.0, rem / 0.28)
        return min(fade_in, fade_out)

    def _resolve_local_rect(self, raw: dict[str, Any]) -> tuple[QRectF | None, QPointF | None, float]:
        bbox = raw.get("bbox")
        pt = raw.get("point")
        dpr = 1.0
        local_rect: QRectF | None = None
        local_pt: QPointF | None = None
        if isinstance(bbox, dict) and bbox.get("width", 0) > 0 and bbox.get("height", 0) > 0:
            tl, dpr = self._phys_to_local(float(bbox["x"]), float(bbox["y"]))
            local_rect = QRectF(tl.x(), tl.y(), float(bbox["width"]) / dpr, float(bbox["height"]) / dpr)
            local_pt = local_rect.center()
        elif isinstance(pt, (list, tuple)) and len(pt) == 2:
            local_pt, dpr = self._phys_to_local(float(pt[0]), float(pt[1]))
        return local_rect, local_pt, dpr

    def _paint_label_pill(self, p: QPainter, anchor: QPointF, text: str, color: QColor, alpha: float) -> None:
        if not text:
            return
        font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        pw = tw + 18.0
        ph = th + 8.0
        x = max(8.0, min(self.width() - pw - 8.0, anchor.x()))
        y = max(8.0, anchor.y() - ph - 8.0)
        if anchor.y() - ph - 8.0 < 8.0:
            y = min(self.height() - ph - 8.0, anchor.y() + 8.0)
        pill = QRectF(x, y, pw, ph)
        p.save()
        p.setOpacity(alpha)
        p.setBrush(QColor(10, 16, 30, 232))
        p.setPen(QPen(color, 1.4))
        p.drawRoundedRect(pill, 7.0, 7.0)
        p.setFont(font)
        p.setPen(QColor("#f8fafc"))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def _paint_spotlight(self, p: QPainter, item: ActiveAnnotation, now: float) -> None:
        alpha = self._fade_factor(item, now) * float(item.data.get("opacity", 0.9))
        if alpha <= 0.01:
            return
        raw = item.data
        local_rect, local_pt, _ = self._resolve_local_rect(raw)
        if local_rect is None and local_pt is not None:
            local_rect = QRectF(local_pt.x() - 75, local_pt.y() - 45, 150, 90)
        if local_rect is None:
            return
        cutout = local_rect.adjusted(-10, -10, 10, 10)
        col = _color_from_hex(str(raw.get("color", self._theme_hex)), 240)
        p.save()
        p.setOpacity(alpha)
        outer = QPainterPath()
        outer.addRect(QRectF(0, 0, self.width(), self.height()))
        hole = QPainterPath()
        hole.addRoundedRect(cutout, 14.0, 14.0)
        scrim = outer.subtracted(hole)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(3, 7, 18, 130))
        p.drawPath(scrim)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 80), 8.0))
        p.drawRoundedRect(cutout, 14.0, 14.0)
        p.setPen(QPen(col, 2.5))
        p.drawRoundedRect(cutout, 14.0, 14.0)
        p.restore()
        self._paint_label_pill(p, cutout.topLeft(), str(raw.get("label", "")), col, alpha)

    def _paint_annotation(self, p: QPainter, item: ActiveAnnotation, now: float) -> None:
        alpha = self._fade_factor(item, now) * float(item.data.get("opacity", 0.9))
        if alpha <= 0.01:
            return
        raw = item.data
        style = str(raw.get("style", "box")).lower()
        col = _color_from_hex(str(raw.get("color", "#10b981")), 255)
        stroke_w = max(1.0, float(raw.get("stroke_width", 3)))
        label = str(raw.get("label", ""))
        title = str(raw.get("title", ""))
        local_rect, local_pt, _ = self._resolve_local_rect(raw)

        p.save()
        p.setOpacity(alpha)

        if style == "highlight":
            target = local_rect or (QRectF(local_pt.x() - 60, local_pt.y() - 16, 120, 32) if local_pt else None)
            if target is not None:
                padded = target.adjusted(-4.0, -2.0, 4.0, 2.0)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 74))
                p.drawRoundedRect(padded, 6.0, 6.0)
                p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 205), 1.6))
                p.drawLine(padded.bottomLeft(), padded.bottomRight())
                if label:
                    self._paint_label_pill(p, padded.topLeft(), label, col, alpha)
        elif style in {"box", "circle", "pulse"}:
            target = local_rect or (QRectF(local_pt.x() - 44, local_pt.y() - 44, 88, 88) if local_pt else None)
            if target is not None:
                pulse_expand = 0.0
                if style == "pulse":
                    pulse_expand = 6.0 * (0.5 + 0.5 * math.sin(now * 6.0))
                drawn = target.adjusted(-pulse_expand, -pulse_expand, pulse_expand, pulse_expand)
                if style == "circle":
                    pad_x = max(12.0, drawn.width() * 0.14)
                    pad_y = max(10.0, drawn.height() * 0.18)
                    drawn = QRectF(
                        max(8.0, drawn.left() - pad_x),
                        max(8.0, drawn.top() - pad_y),
                        min(self.width() - 16.0, drawn.width() + 2.0 * pad_x),
                        min(self.height() - 16.0, drawn.height() + 2.0 * pad_y),
                    )
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 26))
                p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 70), stroke_w + 5.0))
                if style == "circle":
                    p.drawEllipse(drawn)
                else:
                    p.drawRoundedRect(drawn, 10.0, 10.0)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(col, stroke_w))
                if style == "circle":
                    p.drawEllipse(drawn)
                else:
                    p.drawRoundedRect(drawn, 10.0, 10.0)
                self._paint_label_pill(p, drawn.topLeft(), label, col, alpha)
        elif style == "dot" and local_pt is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col.red(), col.green(), col.blue(), 75))
            p.drawEllipse(local_pt, 18.0, 18.0)
            p.setBrush(col)
            p.drawEllipse(local_pt, 8.0, 8.0)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(local_pt, 3.0, 3.0)
            self._paint_label_pill(p, QPointF(local_pt.x() + 14.0, local_pt.y()), label, col, alpha)
        elif style == "arrow":
            tip = local_pt or (local_rect.center() if local_rect else None)
            if tip is not None:
                raw_from = raw.get("arrow_from")
                if local_rect is not None:
                    p.setBrush(QColor(col.red(), col.green(), col.blue(), 24))
                    p.setPen(QPen(col, 2.2))
                    p.drawRoundedRect(local_rect, 8.0, 8.0)
                if isinstance(raw_from, (list, tuple)) and len(raw_from) == 2:
                    tail, _ = self._phys_to_local(float(raw_from[0]), float(raw_from[1]))
                elif local_rect is not None:
                    # Point at outer edge of target box so arrow doesn't obscure inner text.
                    if local_rect.left() > 150.0:
                        tip = QPointF(local_rect.left() - 4.0, local_rect.center().y())
                        tail = QPointF(max(14.0, tip.x() - 110.0), max(18.0, tip.y() - 48.0))
                    elif self.width() - local_rect.right() > 150.0:
                        tip = QPointF(local_rect.right() + 4.0, local_rect.center().y())
                        tail = QPointF(min(self.width() - 14.0, tip.x() + 110.0), max(18.0, tip.y() - 48.0))
                    elif local_rect.top() > 130.0:
                        tip = QPointF(local_rect.center().x(), local_rect.top() - 4.0)
                        tail = QPointF(tip.x(), max(14.0, tip.y() - 95.0))
                    else:
                        tip = QPointF(local_rect.center().x(), local_rect.bottom() + 4.0)
                        tail = QPointF(tip.x(), min(self.height() - 14.0, tip.y() + 95.0))
                else:
                    tail = QPointF(max(12.0, tip.x() - 120.0), max(12.0, tip.y() - 90.0))
                self._paint_arrow_vector(p, tail, tip, col, stroke_w)
                self._paint_label_pill(p, tail, label, col, alpha)
        elif style in {"line", "freehand"}:
            raw_pts = raw.get("points") or []
            if len(raw_pts) >= 2:
                pts = [self._phys_to_local(float(pt[0]), float(pt[1]))[0] for pt in raw_pts if len(pt) == 2]
                if len(pts) >= 2:
                    path = QPainterPath(pts[0])
                    if style == "freehand" and len(pts) >= 3:
                        for idx in range(1, len(pts) - 1):
                            mid = QPointF((pts[idx].x() + pts[idx + 1].x()) / 2.0, (pts[idx].y() + pts[idx + 1].y()) / 2.0)
                            path.quadTo(pts[idx], mid)
                        path.lineTo(pts[-1])
                    else:
                        for pt in pts[1:]:
                            path.lineTo(pt)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    glow_pen = QPen(QColor(col.red(), col.green(), col.blue(), 75), stroke_w + 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                    p.setPen(glow_pen)
                    p.drawPath(path)
                    main_pen = QPen(col, stroke_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                    p.setPen(main_pen)
                    p.drawPath(path)
                    if label:
                        self._paint_label_pill(p, pts[0], label, col, alpha)
        elif style in {"text", "note"}:
            anchor = local_pt or (local_rect.topLeft() if local_rect else QPointF(140.0, 140.0))
            self._paint_note_card(
                p, anchor, title, label, col, int(raw.get("font_size", 14)), target_rect=local_rect
            )

        p.restore()

    def _paint_arrow_vector(self, p: QPainter, tail: QPointF, tip: QPointF, col: QColor, stroke_w: float) -> None:
        dx = tip.x() - tail.x()
        dy = tip.y() - tail.y()
        dist = math.hypot(dx, dy)
        if dist < 2.0:
            return
        ux, uy = dx / dist, dy / dist
        shaft_end = QPointF(tip.x() - ux * 14.0, tip.y() - uy * 14.0)
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 80), stroke_w + 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(tail, shaft_end)
        p.setPen(QPen(col, stroke_w + 0.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(tail, shaft_end)

        px, py = -uy, ux
        head = QPolygonF(
            [
                tip,
                QPointF(tip.x() - ux * 17.0 + px * 8.0, tip.y() - uy * 17.0 + py * 8.0),
                QPointF(tip.x() - ux * 17.0 - px * 8.0, tip.y() - uy * 17.0 - py * 8.0),
            ]
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(head)

    def _paint_note_card(
        self,
        p: QPainter,
        anchor: QPointF,
        title: str,
        body: str,
        col: QColor,
        font_size: int,
        target_rect: QRectF | None = None,
    ) -> None:
        text = body or title or "Note"
        max_w = 340.0
        title_font = QFont("Segoe UI", max(10, font_size), QFont.Weight.Bold)
        body_font = QFont("Segoe UI", max(9, font_size - 1))
        fm_body = QFontMetrics(body_font)
        fm_title = QFontMetrics(title_font)

        body_rect_bound = fm_body.boundingRect(
            QRectF(0, 0, max_w - 32.0, 400.0).toRect(),
            int(Qt.TextFlag.TextWordWrap),
            text,
        )
        title_h = (fm_title.height() + 6.0) if title else 0.0
        title_w = fm_title.horizontalAdvance(title) if title else 0.0
        card_w = max(170.0, min(max_w, max(float(body_rect_bound.width()), title_w) + 34.0))
        card_h = title_h + float(body_rect_bound.height()) + 22.0

        margin = 12.0
        if target_rect is not None:
            # Subtle highlight box around the anchored target so the text isn't obscured.
            p.setBrush(QColor(col.red(), col.green(), col.blue(), 22))
            p.setPen(QPen(col, 2.0))
            p.drawRoundedRect(target_rect, 8.0, 8.0)

            # Place floating card beside target_rect (right -> left -> above -> below) without overlap.
            if self.width() - target_rect.right() - margin >= card_w + 26.0:
                cx = target_rect.right() + 26.0
                cy = target_rect.center().y() - card_h / 2.0
                card_pt_side = "left"
            elif target_rect.left() - margin >= card_w + 26.0:
                cx = target_rect.left() - card_w - 26.0
                cy = target_rect.center().y() - card_h / 2.0
                card_pt_side = "right"
            elif target_rect.top() - margin >= card_h + 22.0:
                cx = target_rect.center().x() - card_w / 2.0
                cy = target_rect.top() - card_h - 22.0
                card_pt_side = "bottom"
            else:
                cx = target_rect.center().x() - card_w / 2.0
                cy = target_rect.bottom() + 22.0
                card_pt_side = "top"

            cx = max(margin, min(self.width() - card_w - margin, cx))
            cy = max(margin, min(self.height() - card_h - margin, cy))
            card = QRectF(cx, cy, card_w, card_h)

            if card_pt_side == "left":
                tgt_pt = QPointF(target_rect.right(), target_rect.center().y())
                crd_pt = QPointF(card.left(), card.center().y())
            elif card_pt_side == "right":
                tgt_pt = QPointF(target_rect.left(), target_rect.center().y())
                crd_pt = QPointF(card.right(), card.center().y())
            elif card_pt_side == "bottom":
                tgt_pt = QPointF(target_rect.center().x(), target_rect.top())
                crd_pt = QPointF(card.center().x(), card.bottom())
            else:
                tgt_pt = QPointF(target_rect.center().x(), target_rect.bottom())
                crd_pt = QPointF(card.center().x(), card.top())

            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 85), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(tgt_pt, crd_pt)
            p.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(tgt_pt, crd_pt)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(tgt_pt, 4.0, 4.0)
        else:
            cx = max(margin, min(self.width() - card_w - margin, anchor.x()))
            cy = max(margin, min(self.height() - card_h - margin, anchor.y()))
            card = QRectF(cx, cy, card_w, card_h)

        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 190), 1.4))
        p.setBrush(QColor(10, 16, 32, 236))
        p.drawRoundedRect(card, 11.0, 11.0)

        # Colored left accent bar
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(card.left() + 6.0, card.top() + 8.0, 4.0, card.height() - 16.0), 2.0, 2.0)

        tx = card.left() + 18.0
        ty = card.top() + 10.0
        if title:
            p.setFont(title_font)
            p.setPen(QColor("#f8fafc"))
            p.drawText(QRectF(tx, ty, card_w - 26.0, title_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            ty += title_h
        p.setFont(body_font)
        p.setPen(QColor("#cbd5e1"))
        p.drawText(
            QRectF(tx, ty, card_w - 26.0, card.bottom() - ty - 8.0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
            text,
        )

    def _paint_cursor_effects(self, p: QPainter, now: float) -> None:
        if self._drag_line is not None:
            sx, sy, ex, ey, exp = self._drag_line
            p_start, _ = self._phys_to_local(sx, sy)
            p_end, _ = self._phys_to_local(ex, ey)
            alpha = min(1.0, max(0.0, (exp - now) / 0.4))
            col = _color_from_hex(self._theme_hex, int(210 * alpha))
            p.save()
            pen = QPen(col, 2.5, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(p_start, p_end)
            p.restore()

        if self._scroll_hint is not None:
            sx, sy, delta_y, exp = self._scroll_hint
            pos, _ = self._phys_to_local(sx, sy)
            alpha = min(1.0, max(0.0, (exp - now) / 0.3))
            col = _color_from_hex(self._theme_hex, 255)
            label = "↑ Scroll Up" if delta_y > 0 else "↓ Scroll Down"
            self._paint_label_pill(p, QPointF(pos.x() + 18.0, pos.y() + 28.0), label, col, alpha)

        for rip in self._ripples:
            prog = (now - rip.created_at) / rip.duration_s
            if prog < 0.0 or prog > 1.0:
                continue
            pos, _ = self._phys_to_local(rip.x, rip.y)
            col = _color_from_hex(rip.color)
            rings = [prog]
            if rip.action == "double_click" and prog > 0.22:
                rings.append((prog - 0.22) / 0.78)
            for rp in rings:
                radius = 6.0 + 34.0 * rp
                alpha = int(230 * (1.0 - rp) ** 1.4)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), alpha), 2.8 * (1.0 - 0.5 * rp)))
                p.drawEllipse(pos, radius, radius)

    def _paint_ghost_cursor(self, p: QPainter, now: float) -> None:
        age = now - self._cursor_last_active
        fade = 1.0 if age < 1.7 else max(0.0, 1.0 - (age - 1.7) / 0.5)
        if fade <= 0.01:
            return
        accent = _color_from_hex(self._theme_hex)

        # Luminous trailing breadcrumbs
        for idx, (tx, ty, ts) in enumerate(self._cursor_trail):
            t_age = (now - ts) / 0.28
            if t_age >= 1.0:
                continue
            lpt, _ = self._phys_to_local(tx, ty)
            tr = max(2.0, 5.5 * (1.0 - t_age))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), int(120 * (1.0 - t_age) * fade)))
            p.drawEllipse(lpt, tr, tr)

        tip, _ = self._phys_to_local(self._cursor_pos[0], self._cursor_pos[1])
        p.save()
        p.setOpacity(fade)

        # Vector pointer arrow (Figma multiplayer style)
        cursor_poly = QPolygonF(
            [
                tip,
                QPointF(tip.x() + 2.0, tip.y() + 20.0),
                QPointF(tip.x() + 7.5, tip.y() + 15.0),
                QPointF(tip.x() + 13.0, tip.y() + 22.0),
                QPointF(tip.x() + 15.5, tip.y() + 20.0),
                QPointF(tip.x() + 10.5, tip.y() + 13.2),
                QPointF(tip.x() + 17.5, tip.y() + 12.2),
            ]
        )
        p.setPen(QPen(QColor("#ffffff"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(accent)
        p.drawPolygon(cursor_poly)

        # Companion Name Badge beside cursor
        badge_text = f"✦ {self._companion_label}"
        font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        fm = QFontMetrics(font)
        bw = fm.horizontalAdvance(badge_text) + 16.0
        bh = fm.height() + 6.0
        bx = min(self.width() - bw - 8.0, tip.x() + 18.0)
        by = min(self.height() - bh - 8.0, tip.y() + 16.0)
        badge_rect = QRectF(bx, by, bw, bh)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 238))
        p.drawRoundedRect(badge_rect, 9.0, 9.0)
        p.setFont(font)
        p.setPen(QColor("#04101f"))
        p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)
        p.restore()

    def _paint_keycap_hud(self, p: QPainter, hud: KeycapHUDState, now: float) -> None:
        rem = hud.expires_at - now
        fade = min(1.0, max(0.0, (now - hud.created_at) / 0.12), max(0.0, rem / 0.25))
        if fade <= 0.01:
            return
        scr = QGuiApplication.primaryScreen()
        p_geo = scr.geometry() if scr else QRectF(0, 0, 1920, 1080).toRect()
        local_center = QPointF(self.mapFromGlobal(p_geo.center()).x(), self.mapFromGlobal(p_geo.bottomLeft()).y() - 78.0)

        font = QFont("Segoe UI", 11, QFont.Weight.Bold)
        fm = QFontMetrics(font)
        accent = _color_from_hex(self._theme_hex)

        chips = [_format_key_label(k) for k in hud.keys]
        if hud.text and not chips:
            preview = hud.text if len(hud.text) <= 28 else hud.text[:25] + "..."
            chips = [f"⌨ {preview}"]

        gap = 8.0
        plus_w = 14.0
        chip_widths = [max(34.0, fm.horizontalAdvance(c) + 22.0) for c in chips]
        total_w = sum(chip_widths) + (max(0, len(chips) - 1) * (gap * 2 + plus_w)) + 26.0
        hud_h = 46.0
        hud_rect = QRectF(local_center.x() - total_w / 2.0, local_center.y() - hud_h / 2.0, total_w, hud_h)

        p.save()
        p.setOpacity(fade)
        p.setBrush(QColor(10, 16, 32, 234))
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 170), 1.4))
        p.drawRoundedRect(hud_rect, 14.0, 14.0)

        x = hud_rect.left() + 13.0
        for idx, (label, cw) in enumerate(zip(chips, chip_widths)):
            chip_rect = QRectF(x, hud_rect.top() + 8.0, cw, hud_h - 16.0)
            p.setBrush(QColor(30, 41, 59, 235))
            p.setPen(QPen(QColor(148, 163, 184, 150), 1.0))
            p.drawRoundedRect(chip_rect, 7.0, 7.0)
            p.setFont(font)
            p.setPen(QColor("#f8fafc"))
            p.drawText(chip_rect, Qt.AlignmentFlag.AlignCenter, label)
            x += cw
            if idx < len(chips) - 1:
                x += gap
                p.setPen(QColor("#94a3b8"))
                p.drawText(QRectF(x, hud_rect.top(), plus_w, hud_h), Qt.AlignmentFlag.AlignCenter, "+")
                x += plus_w + gap
        p.restore()


class OverlayController:
    """Coordinates stdin IPC commands with CompanionOrbWindow, ScreenCanvasWindow, and System Tray."""

    def __init__(self) -> None:
        self._cmd_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._orb = CompanionOrbWindow()
        self._canvas = ScreenCanvasWindow()
        self._tray = self._create_tray_icon()
        self._last_time = time.monotonic()

        self._stdin_thread = threading.Thread(
            target=self._read_stdin, name="deskpilot-qt-stdin", daemon=True
        )
        self._stdin_thread.start()

        self._timer = QTimer()
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def _create_tray_icon(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        pix = QPixmap(64, 64)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        grad = QRadialGradient(QPointF(22, 20), 42)
        grad.setColorAt(0.0, QColor("#22d3ee"))
        grad.setColorAt(0.55, QColor("#0284c7"))
        grad.setColorAt(1.0, QColor("#0f172a"))
        p.setPen(QPen(QColor("#38bdf8"), 3.0))
        p.setBrush(grad)
        p.drawEllipse(QRectF(5, 5, 54, 54))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f8fafc"))
        p.drawRoundedRect(QRectF(20, 26, 7, 11), 2.5, 2.5)
        p.drawRoundedRect(QRectF(37, 26, 7, 11), 2.5, 2.5)
        p.end()

        tray = QSystemTrayIcon(QIcon(pix))
        tray.setToolTip("DeskPilot — Hybrid Desktop Companion")
        menu = QMenu()
        menu.addAction("Open Web Cockpit", lambda: _emit_event("open_dashboard"))
        menu.addAction("Toggle Voice Listening", lambda: _emit_event("toggle_voice"))
        menu.addAction("Show / Hide Companion Orb", lambda: _emit_event("toggle_companion"))
        menu.addAction("Switch Guide / Act Mode", lambda: _emit_event("toggle_mode"))
        menu.addAction("Clear Screen Drawings", lambda: _emit_event("clear_annotations"))
        menu.addAction("Emergency Stop / Reset", lambda: _emit_event("kill_switch"))
        menu.addSeparator()
        menu.addAction("Quit DeskPilot", lambda: _emit_event("quit_app"))
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            _emit_event("open_dashboard")

    def _read_stdin(self) -> None:
        try:
            for raw in sys.stdin:
                line = raw.strip()
                if not line:
                    continue
                try:
                    cmd = json.loads(line)
                    self._cmd_queue.put(cmd)
                except Exception:
                    continue
        except Exception:
            pass
        self._cmd_queue.put({"cmd": "quit"})

    def _tick(self) -> None:
        while True:
            try:
                msg = self._cmd_queue.get_nowait()
            except queue.Empty:
                break
            cmd = msg.get("cmd")
            if cmd == "quit":
                self._timer.stop()
                if self._tray is not None:
                    self._tray.hide()
                self._canvas.hide()
                self._orb.hide()
                QApplication.quit()
                return
            elif cmd == "set_config":
                cfg = msg.get("config") or {}
                self._canvas.set_appearance(
                    str(cfg.get("label", "DeskPilot")),
                    str(cfg.get("theme", "cyan")),
                )
                self._orb.apply_config(cfg)
            elif cmd == "set_state":
                self._orb.apply_state(
                    str(msg.get("mood", "idle")),
                    str(msg.get("status_text", "")),
                    str(msg.get("safety_mode", "guide")),
                    bool(msg.get("killed", False)),
                    float(msg.get("audio_level", 0.0)),
                )
            elif cmd == "show_annotations":
                self._canvas.add_annotations(list(msg.get("annotations") or []))
            elif cmd == "clear_annotations":
                self._canvas.clear_annotations(msg.get("annotation_id"))
            elif cmd == "cursor":
                self._canvas.trigger_cursor(dict(msg.get("event") or {}))
            elif cmd == "keycap":
                self._canvas.trigger_keycap(dict(msg.get("event") or {}))

        now = time.monotonic()
        dt = max(0.001, min(0.1, now - self._last_time))
        self._last_time = now
        self._orb.step_animation(dt)
        self._canvas.step_animation(now)


def main() -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    _controller = OverlayController()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
