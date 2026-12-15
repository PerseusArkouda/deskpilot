from __future__ import annotations

import gc
import logging
import math
import os
import queue
import sys
import threading
import time
from typing import Any, Callable

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import (
    CompanionMood,
    GhostCursorEvent,
    KeycapEvent,
    OverlayAnnotation,
    SafetyMode,
)

logger = logging.getLogger("deskpilot.overlay")

_CHROMA_BG = "#ff00ff"
_CHROMA_COLORREF = 0x00FF00FF  # BGR COLORREF for pure magenta (#ff00ff)

_MOOD_PALETTE: dict[CompanionMood, dict[str, str]] = {
    CompanionMood.IDLE: {"ring": "#10b981", "core": "#0f172a", "eye": "#34d399", "badge": "#10b981"},
    CompanionMood.LISTENING: {"ring": "#22d3ee", "core": "#083344", "eye": "#67e8f9", "badge": "#22d3ee"},
    CompanionMood.SCANNING: {"ring": "#06b6d4", "core": "#082f49", "eye": "#67e8f9", "badge": "#06b6d4"},
    CompanionMood.THINKING: {"ring": "#a855f7", "core": "#2e1065", "eye": "#d8b4fe", "badge": "#a855f7"},
    CompanionMood.SPEAKING: {"ring": "#c084fc", "core": "#2e1065", "eye": "#e9d5ff", "badge": "#c084fc"},
    CompanionMood.GUIDING: {"ring": "#10b981", "core": "#064e3b", "eye": "#a7f3d0", "badge": "#10b981"},
    CompanionMood.ACTING: {"ring": "#38bdf8", "core": "#0c4a6e", "eye": "#bae6fd", "badge": "#38bdf8"},
    CompanionMood.BLOCKED: {"ring": "#f59e0b", "core": "#451a03", "eye": "#fcd34d", "badge": "#f59e0b"},
    CompanionMood.KILLED: {"ring": "#ef4444", "core": "#450a0a", "eye": "#fca5a5", "badge": "#ef4444"},
}


class NoopOverlayService:
    """Headless-safe overlay & companion stub used in CI or when GUI is disabled."""

    def __init__(self) -> None:
        self.annotations: list[OverlayAnnotation] = []
        self.cursor_events: list[GhostCursorEvent] = []
        self.keycap_events: list[KeycapEvent] = []
        self.companion_config = CompanionConfig(enabled=False)
        self.companion_mood = CompanionMood.IDLE
        self.companion_text = "Ready"
        self.safety_mode = SafetyMode.GUIDE
        self.killed = False
        self.audio_level = 0.0

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def show_annotation(self, annotation: OverlayAnnotation) -> None:
        self.annotations.append(annotation)

    def show_annotations(self, annotations: list[OverlayAnnotation]) -> None:
        self.annotations.extend(annotations)

    def clear_annotations(self, annotation_id: str | None = None) -> None:
        if annotation_id:
            self.annotations = [a for a in self.annotations if a.id != annotation_id]
        else:
            self.annotations.clear()

    def show_cursor_action(self, event: GhostCursorEvent) -> None:
        self.cursor_events.append(event)

    def show_keycap(self, event: KeycapEvent) -> None:
        self.keycap_events.append(event)

    def set_companion_config(self, config: CompanionConfig) -> None:
        self.companion_config = config

    def set_companion_state(
        self,
        mood: CompanionMood,
        status_text: str = "",
        safety_mode: SafetyMode = SafetyMode.GUIDE,
        killed: bool = False,
        audio_level: float = 0.0,
    ) -> None:
        self.companion_mood = mood
        if status_text:
            self.companion_text = status_text
        self.safety_mode = safety_mode
        self.killed = killed
        self.audio_level = max(0.0, min(1.0, float(audio_level)))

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
        return None


def _apply_win32_window_styles(widget: Any, click_through: bool, opacity: float = 1.0) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        GA_ROOT = 2
        raw_id = int(widget.winfo_id())
        top_hwnd = int(user32.GetAncestor(raw_id, GA_ROOT) or raw_id)
        if not top_hwnd:
            return

        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOPMOST = 0x00000008

        LWA_COLORKEY = 0x00000001
        LWA_ALPHA = 0x00000002

        style = user32.GetWindowLongW(top_hwnd, GWL_EXSTYLE)
        new_style = style | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        if click_through:
            new_style |= WS_EX_TRANSPARENT
        else:
            new_style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(top_hwnd, GWL_EXSTYLE, new_style)

        clamped = max(0.2, min(1.0, float(opacity)))
        if clamped >= 0.99:
            user32.SetLayeredWindowAttributes(top_hwnd, _CHROMA_COLORREF, 255, LWA_COLORKEY)
        else:
            alpha_byte = max(30, min(255, int(round(255 * clamped))))
            user32.SetLayeredWindowAttributes(
                top_hwnd, _CHROMA_COLORREF, alpha_byte, LWA_COLORKEY | LWA_ALPHA
            )
    except Exception as exc:
        logger.debug("Win32 style setup failed: %s", exc)


class TkOverlayService:
    """Thread-isolated bounded click-through screen overlay + always-visible Ambient Companion Pet."""

    def __init__(
        self,
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
    ) -> None:
        self._enable_overlay = enable_overlay
        self._companion_cfg = companion_config or CompanionConfig()
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._started = threading.Event()
        self._running = False
        self._degraded = False

        self._mood = CompanionMood.IDLE
        self._status_text = "Ready"
        self._safety_mode = SafetyMode.GUIDE
        self._killed = False

        self._on_toggle_mode: Callable[[], None] | None = None
        self._on_kill_switch: Callable[[], None] | None = None
        self._on_open_dashboard: Callable[[], None] | None = None
        self._on_hide_companion: Callable[[], None] | None = None
        self._on_clear_annotations: Callable[[], None] | None = None
        self._on_toggle_voice: Callable[[], None] | None = None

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
        self._on_toggle_voice = on_toggle_voice

    def start(self) -> None:
        if self._running or os.environ.get("DESKPILOT_HEADLESS") == "1":
            return
        if not self._enable_overlay and not self._companion_cfg.enabled:
            return
        self._started.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._run_tk_loop, name="deskpilot-overlay", daemon=True
        )
        self._thread.start()
        self._started.wait(timeout=2.5)

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._queue.put(("stop", None))
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None

    def show_annotation(self, annotation: OverlayAnnotation) -> None:
        if self._degraded or not self._enable_overlay:
            return
        if not self._running:
            self.start()
        self._queue.put(("show", annotation))

    def show_annotations(self, annotations: list[OverlayAnnotation]) -> None:
        for ann in annotations:
            self.show_annotation(ann)

    def clear_annotations(self, annotation_id: str | None = None) -> None:
        if not self._running or self._degraded:
            return
        self._queue.put(("clear", annotation_id))

    def show_cursor_action(self, event: GhostCursorEvent) -> None:
        return None

    def show_keycap(self, event: KeycapEvent) -> None:
        return None

    def set_companion_config(self, config: CompanionConfig) -> None:
        self._companion_cfg = config
        if config.enabled and not self._running and os.environ.get("DESKPILOT_HEADLESS") != "1":
            self.start()
        if self._running and not self._degraded:
            self._queue.put(("companion_config", config))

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
        if self._running and not self._degraded:
            self._queue.put(
                (
                    "companion_state",
                    {
                        "mood": mood,
                        "status_text": self._status_text,
                        "safety_mode": safety_mode,
                        "killed": killed,
                    },
                )
            )

    def _run_tk_loop(self) -> None:
        try:
            import tkinter as tk
        except Exception as exc:
            logger.warning("Tkinter unavailable; running overlay in noop mode: %s", exc)
            self._degraded = True
            self._started.set()
            return

        try:
            root = tk.Tk()
        except Exception as exc:
            logger.warning("Cannot initialize Tk display; running overlay in noop mode: %s", exc)
            self._degraded = True
            self._started.set()
            return

        # Keep root permanently hidden; every overlay & the companion pet live in bounded Toplevels.
        root.withdraw()

        # --- Ambient Companion Pet Toplevel ---
        pet_win = tk.Toplevel(root)
        pet_win.overrideredirect(True)
        pet_win.configure(bg=_CHROMA_BG)
        pet_win.attributes("-topmost", True)
        if sys.platform == "win32":
            pet_win.attributes("-transparentcolor", _CHROMA_BG)
        elif sys.platform == "darwin":
            try:
                pet_win.attributes("-transparent", True)
            except Exception:
                pet_win.attributes("-alpha", self._companion_cfg.opacity)
        else:
            pet_win.attributes("-alpha", self._companion_cfg.opacity)

        pet_w = 230
        pet_h = 96
        pet_canvas = tk.Canvas(
            pet_win, width=pet_w, height=pet_h, bg=_CHROMA_BG, highlightthickness=0, bd=0
        )
        pet_canvas.pack(fill="both", expand=True)

        def place_pet_corner(cfg: CompanionConfig) -> None:
            sw = root.winfo_screenwidth()
            sh = root.winfo_screenheight()
            margin_x = 24
            margin_y = 64
            if cfg.corner == "bottom-right":
                px, py = sw - pet_w - margin_x, sh - pet_h - margin_y
            elif cfg.corner == "bottom-left":
                px, py = margin_x, sh - pet_h - margin_y
            elif cfg.corner == "top-right":
                px, py = sw - pet_w - margin_x, 28
            else:
                px, py = margin_x, 28
            pet_win.geometry(f"{pet_w}x{pet_h}+{px}+{py}")

        place_pet_corner(self._companion_cfg)
        pet_win.update()
        _apply_win32_window_styles(pet_win, click_through=False, opacity=self._companion_cfg.opacity)

        if not self._companion_cfg.enabled:
            pet_win.withdraw()

        drag_state = {"x": 0, "y": 0}

        def on_pet_press(event: Any) -> None:
            drag_state["x"] = event.x_root - pet_win.winfo_x()
            drag_state["y"] = event.y_root - pet_win.winfo_y()

        def on_pet_drag(event: Any) -> None:
            nx = event.x_root - drag_state["x"]
            ny = event.y_root - drag_state["y"]
            pet_win.geometry(f"+{nx}+{ny}")

        def on_pet_double_click(_event: Any) -> None:
            if self._on_kill_switch:
                threading.Thread(target=self._on_kill_switch, daemon=True).start()

        menu = tk.Menu(pet_win, tearoff=0, bg="#0f172a", fg="#e2e8f0", activebackground="#1e293b")
        menu.add_command(
            label="Toggle Guide / Act Mode",
            command=lambda: self._on_toggle_mode
            and threading.Thread(target=self._on_toggle_mode, daemon=True).start(),
        )
        menu.add_command(
            label="Emergency Kill-Switch / Reset",
            command=lambda: self._on_kill_switch
            and threading.Thread(target=self._on_kill_switch, daemon=True).start(),
        )
        menu.add_command(
            label="Open Web Cockpit",
            command=lambda: self._on_open_dashboard
            and threading.Thread(target=self._on_open_dashboard, daemon=True).start(),
        )
        menu.add_separator()
        menu.add_command(
            label="Hide Companion",
            command=lambda: self._on_hide_companion
            and threading.Thread(target=self._on_hide_companion, daemon=True).start(),
        )

        def on_pet_right_click(event: Any) -> None:
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        pet_canvas.bind("<ButtonPress-1>", on_pet_press)
        pet_canvas.bind("<B1-Motion>", on_pet_drag)
        pet_canvas.bind("<Double-Button-1>", on_pet_double_click)
        pet_canvas.bind("<Button-3>", on_pet_right_click)

        # Bounded per-annotation windows: id -> (Toplevel, after_id)
        active_items: dict[str, tuple[Any, str]] = {}
        anim_tick = {"phase": 0.0, "last_blink": time.monotonic()}
        poll_after_id: str | None = None

        def clear_item(ann_id: str) -> None:
            entry = active_items.pop(ann_id, None)
            if not entry:
                return
            win, after_id = entry
            try:
                root.after_cancel(after_id)
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass

        def draw_annotation(ann: OverlayAnnotation) -> None:
            if not self._enable_overlay:
                return
            clear_item(ann.id)

            # Determine bounding area in physical screen coordinates.
            if ann.bbox is not None:
                bx1, by1, bx2, by2 = ann.bbox.x, ann.bbox.y, ann.bbox.x2, ann.bbox.y2
            elif ann.point is not None:
                px, py = ann.point
                bx1, by1, bx2, by2 = px - 18, py - 18, px + 18, py + 18
            else:
                return

            pad_left = 80
            pad_top = 72
            pad_right = 240
            pad_bottom = 42

            win_x = bx1 - pad_left
            win_y = by1 - pad_top
            win_w = max(260, (bx2 - bx1) + pad_left + pad_right)
            win_h = max(140, (by2 - by1) + pad_top + pad_bottom)

            ann_win = tk.Toplevel(root)
            ann_win.overrideredirect(True)
            ann_win.geometry(f"{win_w}x{win_h}+{win_x}+{win_y}")
            ann_win.configure(bg=_CHROMA_BG)
            ann_win.attributes("-topmost", True)
            if sys.platform == "win32":
                ann_win.attributes("-transparentcolor", _CHROMA_BG)
            elif sys.platform == "darwin":
                try:
                    ann_win.attributes("-transparent", True)
                except Exception:
                    ann_win.attributes("-alpha", 0.92)
            else:
                ann_win.attributes("-alpha", 0.92)

            c = tk.Canvas(
                ann_win, width=win_w, height=win_h, bg=_CHROMA_BG, highlightthickness=0, bd=0
            )
            c.pack(fill="both", expand=True)

            lx1 = bx1 - win_x
            ly1 = by1 - win_y
            lx2 = bx2 - win_x
            ly2 = by2 - win_y

            if ann.bbox is not None:
                c.create_rectangle(lx1 - 2, ly1 - 2, lx2 + 2, ly2 + 2, outline="#0f172a", width=5)
                c.create_rectangle(lx1, ly1, lx2, ly2, outline=ann.color, width=3)
                corner = min(14, max(6, ann.bbox.width // 5), max(6, ann.bbox.height // 5))
                for cx_s, cy_s, dx, dy in (
                    (lx1, ly1, corner, corner),
                    (lx2, ly1, -corner, corner),
                    (lx1, ly2, corner, -corner),
                    (lx2, ly2, -corner, -corner),
                ):
                    c.create_line(cx_s, cy_s, cx_s + dx, cy_s, fill="#ffffff", width=2)
                    c.create_line(cx_s, cy_s, cx_s, cy_s + dy, fill="#ffffff", width=2)
            elif ann.point is not None:
                cx_p = ann.point[0] - win_x
                cy_p = ann.point[1] - win_y
                r = 14
                c.create_oval(cx_p - r, cy_p - r, cx_p + r, cy_p + r, outline=ann.color, width=3)
                c.create_oval(cx_p - 4, cy_p - 4, cx_p + 4, cy_p + 4, fill=ann.color, outline="#ffffff")

            if ann.style == "arrow":
                if ann.arrow_from:
                    ax, ay = ann.arrow_from[0] - win_x, ann.arrow_from[1] - win_y
                else:
                    ax, ay = max(8, lx1 - 54), max(8, ly1 - 44)
                c.create_line(
                    ax, ay, lx1 - 4, ly1 - 4, fill=ann.color, width=3, arrow=tk.LAST, arrowshape=(12, 14, 5)
                )

            if ann.label:
                pill_x = max(8, lx1)
                pill_y = max(6, ly1 - 30)
                text_w = min(win_w - pill_x - 8, max(96, len(ann.label) * 7 + 22))
                c.create_rectangle(
                    pill_x, pill_y, pill_x + text_w, pill_y + 24, fill="#0f172a", outline=ann.color, width=2
                )
                c.create_rectangle(pill_x, pill_y, pill_x + 5, pill_y + 24, fill=ann.color, outline="")
                c.create_text(
                    pill_x + 12,
                    pill_y + 12,
                    text=ann.label[:44],
                    fill="#f8fafc",
                    anchor="w",
                    font=("Segoe UI", 9, "bold"),
                )

            ann_win.update()
            _apply_win32_window_styles(ann_win, click_through=True, opacity=1.0)
            after_id = root.after(max(400, ann.duration_ms), lambda aid=ann.id: clear_item(aid))
            active_items[ann.id] = (ann_win, after_id)

        def render_companion() -> None:
            if not self._companion_cfg.enabled:
                return
            pet_canvas.delete("all")
            cfg = self._companion_cfg
            mood = self._mood
            pal = _MOOD_PALETTE.get(mood, _MOOD_PALETTE[CompanionMood.IDLE])
            size = max(40, min(72, cfg.size))
            cx = pet_w - size // 2 - 10
            cy = pet_h - size // 2 - 10
            r = size // 2 - 4

            anim_tick["phase"] += 0.14
            pulse = 1.8 * math.sin(anim_tick["phase"])

            pet_canvas.create_oval(
                cx - r - 3 - pulse * 0.4,
                cy - r - 3 - pulse * 0.4,
                cx + r + 3 + pulse * 0.4,
                cy + r + 3 + pulse * 0.4,
                outline=pal["ring"],
                width=2,
            )
            pet_canvas.create_oval(
                cx - r, cy - r, cx + r, cy + r, fill=pal["core"], outline=pal["ring"], width=2.5
            )

            if mood in (CompanionMood.SCANNING, CompanionMood.ACTING):
                start_deg = (anim_tick["phase"] * 65) % 360
                pet_canvas.create_arc(
                    cx - r - 3,
                    cy - r - 3,
                    cx + r + 3,
                    cy + r + 3,
                    start=start_deg,
                    extent=85,
                    style="arc",
                    outline="#ffffff",
                    width=2,
                )

            now = time.monotonic()
            blinking = (now - anim_tick["last_blink"]) > 4.2
            if blinking and (now - anim_tick["last_blink"]) > 4.36:
                anim_tick["last_blink"] = now
                blinking = False

            eye_offset_x = max(5, r // 3)
            eye_y = cy - 2
            if mood == CompanionMood.KILLED:
                d = max(5, r // 3)
                pet_canvas.create_line(cx - d, cy - d, cx + d, cy + d, fill=pal["eye"], width=3)
                pet_canvas.create_line(cx + d, cy - d, cx - d, cy + d, fill=pal["eye"], width=3)
            elif blinking:
                pet_canvas.create_line(
                    cx - eye_offset_x - 3, eye_y, cx - eye_offset_x + 3, eye_y, fill=pal["eye"], width=2
                )
                pet_canvas.create_line(
                    cx + eye_offset_x - 3, eye_y, cx + eye_offset_x + 3, eye_y, fill=pal["eye"], width=2
                )
            else:
                er = 3.2 if mood != CompanionMood.ACTING else 4.0
                pet_canvas.create_oval(
                    cx - eye_offset_x - er,
                    eye_y - er,
                    cx - eye_offset_x + er,
                    eye_y + er,
                    fill=pal["eye"],
                    outline="",
                )
                pet_canvas.create_oval(
                    cx + eye_offset_x - er,
                    eye_y - er,
                    cx + eye_offset_x + er,
                    eye_y + er,
                    fill=pal["eye"],
                    outline="",
                )

            mode_label = "STOP" if self._killed else self._safety_mode.value.upper()
            badge_fill = (
                "#ef4444"
                if self._killed
                else ("#0284c7" if self._safety_mode == SafetyMode.ACT else "#059669")
            )
            pet_canvas.create_rectangle(
                cx - 19, cy + r - 6, cx + 19, cy + r + 8, fill=badge_fill, outline="#0f172a", width=1
            )
            pet_canvas.create_text(
                cx, cy + r + 1, text=mode_label, fill="#ffffff", font=("Segoe UI", 7, "bold")
            )

            if cfg.show_status_bubble and (mood != CompanionMood.IDLE or self._killed):
                label = (self._status_text or mood.value.title())[:26]
                bw = max(78, len(label) * 6 + 20)
                bx2 = cx - r - 10
                bx1 = max(4, bx2 - bw)
                by1 = cy - 13
                by2 = cy + 13
                pet_canvas.create_rectangle(
                    bx1, by1, bx2, by2, fill="#0f172a", outline=pal["ring"], width=1.5
                )
                pet_canvas.create_text(
                    (bx1 + bx2) / 2,
                    (by1 + by2) / 2,
                    text=label,
                    fill="#f1f5f9",
                    font=("Segoe UI", 8, "bold"),
                )

        def poll_queue() -> None:
            nonlocal poll_after_id
            if not self._running:
                root.quit()
                return
            try:
                while True:
                    cmd, payload = self._queue.get_nowait()
                    if cmd == "stop":
                        self._running = False
                        root.quit()
                        return
                    elif cmd == "show":
                        draw_annotation(payload)
                    elif cmd == "clear":
                        for aid in list(active_items.keys()):
                            clear_item(aid)
                    elif cmd == "companion_config":
                        cfg: CompanionConfig = payload
                        if cfg.enabled:
                            place_pet_corner(cfg)
                            pet_win.deiconify()
                            pet_win.update()
                            _apply_win32_window_styles(
                                pet_win, click_through=False, opacity=cfg.opacity
                            )
                        else:
                            pet_win.withdraw()
                    elif cmd == "companion_state":
                        self._mood = payload["mood"]
                        self._status_text = payload["status_text"]
                        self._safety_mode = payload["safety_mode"]
                        self._killed = payload["killed"]
            except queue.Empty:
                pass

            render_companion()
            poll_after_id = root.after(70, poll_queue)

        self._started.set()
        poll_after_id = root.after(50, poll_queue)
        try:
            root.mainloop()
        finally:
            if poll_after_id is not None:
                try:
                    root.after_cancel(poll_after_id)
                except Exception:
                    pass
            for aid in list(active_items.keys()):
                clear_item(aid)
            active_items.clear()
            for widget in (menu, pet_canvas, pet_win, root):
                try:
                    widget.destroy()
                except Exception:
                    pass
            del menu, pet_canvas, pet_win, root
            gc.collect()
