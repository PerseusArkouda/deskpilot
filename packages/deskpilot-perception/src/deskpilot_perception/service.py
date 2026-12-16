from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from typing import Any, Callable
import webbrowser

from deskpilot_core.audit import SQLiteAuditStore
from deskpilot_core.config import CompanionConfig, ConfigStore, DeskPilotConfig, SafetyConfig
from deskpilot_core.events import EventBus
from deskpilot_core.models import (
    ActionRequest,
    ActionResult,
    ActionType,
    ActionVerification,
    AuditEntry,
    BBox,
    CompanionMood,
    CompanionState,
    GhostCursorEvent,
    KeycapEvent,
    OverlayAnnotation,
    PerceptionMode,
    PerceptionResult,
    PlatformCapabilities,
    SafetyMode,
    UIElement,
    VLMTestResult,
    WindowActionRequest,
    WindowActionResult,
    WindowActionType,
    WindowContext,
    WindowInfo,
)
from deskpilot_core.ports import AuditSink, PlatformAdapter, VLMProvider
from deskpilot_core.safety import SafetyEngine
from deskpilot_perception.pipeline import HybridPerceptionEngine
from deskpilot_perception.verifier import ActionVerifier
from deskpilot_perception.vlm.client import OpenAICompatibleVLMClient

logger = logging.getLogger("deskpilot.service")


class DeskPilotService:
    """Top-level orchestrator uniting perception, overlay, companion pet, safety, input, and audit."""

    def __init__(
        self,
        platform: PlatformAdapter,
        config_store: ConfigStore | None = None,
        audit_store: AuditSink | None = None,
        vlm_client: VLMProvider | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self.platform = platform
        self.config_store = config_store or ConfigStore()
        self.config: DeskPilotConfig = self.config_store.load()
        self.audit: AuditSink = audit_store or SQLiteAuditStore()
        self.vlm: VLMProvider = vlm_client or OpenAICompatibleVLMClient()
        self.events = event_bus or EventBus()
        self.safety = SafetyEngine(self.config.safety)
        self.perception = HybridPerceptionEngine(self.platform, self.vlm, self.safety)
        self.verifier = ActionVerifier(self.platform)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._companion_mood = CompanionMood.IDLE
        self._companion_text = "Ready"
        self._companion_audio_level = 0.0
        self._on_voice_toggle_handler: Callable[[], Any] | None = None
        self._idle_reset_task: asyncio.Task[None] | None = None
        self._cache_warmer_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.platform.overlay.set_companion_config(self.config.companion)
        self.platform.overlay.set_companion_callbacks(
            on_toggle_mode=self._cb_toggle_mode,
            on_kill_switch=self._cb_toggle_kill_switch,
            on_open_dashboard=self._cb_open_dashboard,
            on_hide_companion=self._cb_hide_companion,
            on_clear_annotations=self._cb_clear_annotations,
            on_toggle_companion=self._cb_toggle_companion,
            on_toggle_voice=self._cb_toggle_voice,
            on_quit_app=self._cb_quit_app,
        )
        await self.platform.startup()
        self.platform.kill_switch.update_thresholds(
            self.config.safety.double_esc_window_ms,
            self.config.safety.mouse_override_px,
        )
        self.platform.kill_switch.start(self._on_kill_switch_threadsafe)
        self._sync_companion(CompanionMood.IDLE, "Ready")
        if self.platform.ocr.available:
            self._cache_warmer_task = asyncio.create_task(
                self._speculative_cache_loop(), name="deskpilot-cache-warmer"
            )
        await self._record_audit(
            category="system",
            event="daemon.started",
            summary=f"DeskPilot started on {self.platform.name} ({self.safety.mode.value} mode)",
        )

    async def stop(self) -> None:
        if self._idle_reset_task and not self._idle_reset_task.done():
            self._idle_reset_task.cancel()
        if self._cache_warmer_task and not self._cache_warmer_task.done():
            self._cache_warmer_task.cancel()
        await self.platform.shutdown()

    async def _speculative_cache_loop(self) -> None:
        """Warm Tier 1.5 OCR cache on settled screen frames so queries answer in <10ms."""
        pending_warm = True
        while True:
            try:
                await asyncio.sleep(1.0)
                if (
                    self.safety.is_killed
                    or not self.config.perception.ocr_enabled
                    or not self.platform.ocr.available
                ):
                    continue
                diff = await self.platform.capture.compute_diff()
                if diff.changed and diff.diff_ratio > 0.004:
                    pending_warm = True
                elif pending_warm:
                    pending_warm = False
                    await self.perception.warm_cache(self.config)
            except asyncio.CancelledError:
                return
            except Exception:
                continue

    def _on_kill_switch_threadsafe(self, reason: str) -> None:
        self.safety.trigger_kill_switch(reason)
        self._sync_companion(CompanionMood.KILLED, f"STOP: {reason}")
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(
                self._publish_kill_event(reason), self._loop
            )

    async def _publish_kill_event(self, reason: str) -> None:
        await self.events.publish("safety.kill_switch", self.safety.snapshot())
        await self._record_audit(
            category="safety",
            event="kill_switch.triggered",
            status="warning",
            summary=f"Emergency kill-switch triggered ({reason})",
            details={"reason": reason},
        )

    def _cb_toggle_mode(self) -> None:
        if self._loop and self._loop.is_running():
            new_mode = (
                SafetyMode.ACT if self.safety.mode == SafetyMode.GUIDE else SafetyMode.GUIDE
            )
            asyncio.run_coroutine_threadsafe(self.set_safety_mode(new_mode), self._loop)

    def _cb_toggle_kill_switch(self) -> None:
        if self._loop and self._loop.is_running():
            if self.safety.is_killed:
                asyncio.run_coroutine_threadsafe(self.reset_kill_switch(), self._loop)
            else:
                asyncio.run_coroutine_threadsafe(
                    self.trigger_kill_switch("companion_double_click"), self._loop
                )

    def _cb_open_dashboard(self) -> None:
        host = self.config.daemon.host
        browser_host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
        url = f"http://{browser_host}:{self.config.daemon.port}"
        try:
            webbrowser.open(url)
        except Exception:
            pass

    def _cb_hide_companion(self) -> None:
        if self._loop and self._loop.is_running():
            cfg = self.config.companion.model_copy(update={"enabled": False})
            asyncio.run_coroutine_threadsafe(self.update_companion_config(cfg), self._loop)

    def _cb_toggle_companion(self) -> None:
        if self._loop and self._loop.is_running():
            cfg = self.config.companion.model_copy(update={"enabled": not self.config.companion.enabled})
            asyncio.run_coroutine_threadsafe(self.update_companion_config(cfg), self._loop)

    def set_voice_toggle_handler(self, handler: Callable[[], Any] | None) -> None:
        self._on_voice_toggle_handler = handler

    def _cb_toggle_voice(self) -> None:
        handler = self._on_voice_toggle_handler
        if handler is None or not self._loop or not self._loop.is_running():
            return
        res = handler()
        if asyncio.iscoroutine(res):
            asyncio.run_coroutine_threadsafe(res, self._loop)

    def _cb_quit_app(self) -> None:
        try:
            os.kill(os.getpid(), signal.SIGINT)
        except Exception:
            pass

    def _cb_clear_annotations(self) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.clear_overlay(), self._loop)

    def _sync_companion(self, mood: CompanionMood, status_text: str, auto_idle_s: float = 0.0) -> None:
        if mood == CompanionMood.IDLE and getattr(self, '_voice_turn_active', False):
            mood = CompanionMood.THINKING
            status_text = 'Working...'
        effective_mood = CompanionMood.KILLED if self.safety.is_killed else mood
        effective_text = (
            f"STOP: {self.safety.kill_reason or 'halted'}"
            if self.safety.is_killed
            else status_text
        )
        self._companion_mood = effective_mood
        self._companion_text = effective_text
        if effective_mood not in {CompanionMood.LISTENING, CompanionMood.SPEAKING}:
            self._companion_audio_level = 0.0
        self.platform.overlay.set_companion_state(
            mood=effective_mood,
            status_text=effective_text,
            safety_mode=self.safety.mode,
            killed=self.safety.is_killed,
            audio_level=self._companion_audio_level,
        )
        if self._idle_reset_task and not self._idle_reset_task.done():
            self._idle_reset_task.cancel()
            self._idle_reset_task = None
        if auto_idle_s > 0 and not self.safety.is_killed and self._loop and self._loop.is_running():
            self._idle_reset_task = self._loop.create_task(self._reset_companion_after(auto_idle_s))

    async def _reset_companion_after(self, delay_s: float) -> None:
        try:
            await asyncio.sleep(delay_s)
            if not self.safety.is_killed:
                self._sync_companion(CompanionMood.IDLE, "Ready")
        except asyncio.CancelledError:
            pass

    async def _record_audit(
        self,
        category: str,
        event: str,
        summary: str,
        status: str = "ok",
        window_title: str = "",
        app_name: str = "",
        duration_ms: float = 0.0,
        details: dict[str, Any] | None = None,
    ) -> AuditEntry:
        entry = AuditEntry(
            category=category,
            event=event,
            status=status,
            window_title=window_title,
            app_name=app_name,
            summary=summary,
            duration_ms=round(duration_ms, 2),
            details=details or {},
        )
        await self.audit.record(entry)
        await self.events.publish("audit.entry", entry.model_dump(mode="json"))
        return entry

    def capabilities(self) -> PlatformCapabilities:
        return self.platform.capabilities()

    def companion_state(self) -> CompanionState:
        return CompanionState(
            enabled=self.config.companion.enabled,
            mood=self._companion_mood,
            status_text=self._companion_text,
            safety_mode=self.safety.mode,
            killed=self.safety.is_killed,
            audio_level=self._companion_audio_level,
        )

    def set_voice_companion_state(
        self,
        mood: CompanionMood,
        status_text: str,
        audio_level: float = 0.0,
        emit_event: bool = True,
    ) -> None:
        self._voice_turn_active = mood in {CompanionMood.THINKING, CompanionMood.LISTENING, CompanionMood.SPEAKING}
        self._companion_audio_level = max(0.0, min(1.0, float(audio_level)))
        self._sync_companion(mood, status_text)
        if emit_event and self._loop and self._loop.is_running():
            payload = self.companion_state().model_dump(mode="json")
            self._loop.create_task(self.events.publish("companion.updated", payload))

    async def update_config(self, new_config: DeskPilotConfig) -> DeskPilotConfig:
        self.config = self.config_store.save(new_config)
        self.safety.update_config(self.config.safety)
        self.platform.kill_switch.update_thresholds(
            self.config.safety.double_esc_window_ms,
            self.config.safety.mouse_override_px,
        )
        self.platform.overlay.set_companion_config(self.config.companion)
        self._sync_companion(self._companion_mood, self._companion_text)
        await self.events.publish("config.updated", self.config.model_dump(mode="json"))
        await self._record_audit(
            category="system",
            event="config.updated",
            summary="Configuration updated via dashboard/API",
        )
        return self.config

    async def update_companion_config(self, companion: CompanionConfig) -> CompanionConfig:
        updated = self.config.model_copy(update={"companion": companion})
        await self.update_config(updated)
        await self.events.publish("companion.updated", self.companion_state().model_dump(mode="json"))
        return companion

    async def set_companion_mood_preview(self, mood: CompanionMood, text: str = "") -> CompanionState:
        self._sync_companion(mood, text or mood.value.title())
        state = self.companion_state()
        await self.events.publish("companion.updated", state.model_dump(mode="json"))
        return state

    async def set_safety_mode(self, mode: SafetyMode) -> dict[str, object]:
        self.safety.set_mode(mode)
        self.config.safety.mode = mode
        self.config_store.save(self.config)
        self._sync_companion(CompanionMood.IDLE, f"Mode: {mode.value.upper()}")
        snap = self.safety.snapshot()
        await self.events.publish("safety.mode_changed", snap)
        await self._record_audit(
            category="safety",
            event="safety.mode_changed",
            summary=f"Safety mode switched to {mode.value.upper()}",
            details={"mode": mode.value},
        )
        return snap

    async def update_blacklist(
        self, apps: list[str], title_patterns: list[str]
    ) -> dict[str, object]:
        new_safety = SafetyConfig(
            mode=self.safety.mode,
            blacklist_apps=apps,
            blacklist_title_patterns=title_patterns,
            double_esc_window_ms=self.config.safety.double_esc_window_ms,
            mouse_override_px=self.config.safety.mouse_override_px,
            preview_before_act_ms=self.config.safety.preview_before_act_ms,
            require_verification=self.config.safety.require_verification,
        )
        updated = self.config.model_copy(update={"safety": new_safety})
        await self.update_config(updated)
        return self.safety.snapshot()

    async def trigger_kill_switch(self, reason: str = "manual") -> dict[str, object]:
        self.safety.trigger_kill_switch(reason)
        self.platform.overlay.clear_annotations()
        self._sync_companion(CompanionMood.KILLED, f"STOP: {reason}")
        snap = self.safety.snapshot()
        await self.events.publish("safety.kill_switch", snap)
        await self._record_audit(
            category="safety",
            event="kill_switch.triggered",
            status="warning",
            summary=f"Kill-switch triggered ({reason})",
            details={"reason": reason},
        )
        return snap

    async def reset_kill_switch(self) -> dict[str, object]:
        self.safety.reset_kill_switch()
        self._sync_companion(CompanionMood.IDLE, "Ready")
        snap = self.safety.snapshot()
        await self.events.publish("safety.kill_switch", snap)
        await self._record_audit(
            category="safety",
            event="kill_switch.reset",
            summary="Kill-switch reset; ready",
        )
        return snap

    async def test_vlm_connection(self) -> VLMTestResult:
        res = await self.vlm.test_connection(self.config.vlm)
        await self._record_audit(
            category="vlm",
            event="vlm.test",
            status="ok" if res.ok else "error",
            summary=f"VLM test {'OK' if res.ok else 'FAILED'} ({res.base_url}, {res.latency_ms} ms)",
            duration_ms=res.latency_ms,
            details=res.model_dump(mode="json"),
        )
        return res

    async def list_vlm_models(self) -> list[str]:
        return await self.vlm.list_models(self.config.vlm)

    async def inspect_screen(
        self,
        mode: PerceptionMode | None = None,
        query: str | None = None,
        max_elements: int | None = None,
        include_diff: bool = True,
        include_screenshot: bool = False,
    ) -> PerceptionResult:
        self._sync_companion(CompanionMood.SCANNING, "Scanning UI...")
        result = await self.perception.inspect(
            config=self.config,
            mode=mode,
            query=query,
            max_elements=max_elements,
            include_diff=include_diff,
            include_screenshot=include_screenshot,
        )
        if result.window.is_blacklisted:
            self._sync_companion(CompanionMood.BLOCKED, "Blacklisted app", auto_idle_s=2.5)
        else:
            self._sync_companion(
                CompanionMood.IDLE,
                f"{len(result.elements)} els ({result.timings.total_ms:.0f}ms)",
                auto_idle_s=2.0,
            )

        await self.events.publish(
            "perception.completed",
            {
                "window": result.window.model_dump(mode="json"),
                "mode_used": result.mode_used.value,
                "fallback_triggered": result.fallback_triggered,
                "element_count": len(result.elements),
                "vlm_count": len(result.vlm_elements),
                "timings": result.timings.model_dump(mode="json"),
            },
        )
        await self._record_audit(
            category="perception",
            event="perception.inspect",
            status="blocked" if result.window.is_blacklisted else "ok",
            window_title=result.window.title,
            app_name=result.window.app_name,
            summary=(
                f"[{result.mode_used.value}] {len(result.elements)} elements "
                f"in {result.timings.total_ms:.1f} ms"
                + (f" (fallback: {result.fallback_reason})" if result.fallback_triggered else "")
            ),
            duration_ms=result.timings.total_ms,
            details={
                "mode_used": result.mode_used.value,
                "fallback_triggered": result.fallback_triggered,
                "fallback_reason": result.fallback_reason,
                "timings": result.timings.model_dump(mode="json"),
            },
        )
        return result

    async def find_element(
        self, target: str, mode: PerceptionMode = PerceptionMode.AUTO
    ) -> tuple[UIElement | None, PerceptionResult]:
        self._sync_companion(CompanionMood.SCANNING, f"Finding: {target[:16]}")
        el, res = await self.perception.find_element(self.config, target=target, mode=mode)
        self._sync_companion(
            CompanionMood.IDLE if el else CompanionMood.BLOCKED,
            f"Found {el.id}" if el else "Not found",
            auto_idle_s=2.0,
        )
        await self._record_audit(
            category="perception",
            event="perception.find",
            status="ok" if el is not None else "warning",
            window_title=res.window.title,
            app_name=res.window.app_name,
            summary=(
                f"Found '{el.name or el.id}' ({el.source.value}) for '{target}'"
                if el is not None
                else f"Target '{target}' not found in '{res.window.title or 'Unknown'}'"
            ),
            duration_ms=res.timings.total_ms,
            details={
                "target": target,
                "found": el is not None,
                "matched_id": el.id if el else None,
                "matched_source": el.source.value if el else None,
                "matched_name": el.name if el else None,
                "bbox": el.bbox.model_dump(mode="json") if el else None,
                "fallback_reason": res.fallback_reason,
            },
        )
        return el, res

    async def inspect_region(self, bbox: BBox, prompt: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._sync_companion(CompanionMood.THINKING, "Reading region...")
        answer, window = await self.perception.inspect_region(self.config, bbox, prompt)
        elapsed = (time.perf_counter() - t0) * 1000.0
        self._sync_companion(CompanionMood.IDLE, "Ready", auto_idle_s=1.5)
        await self._record_audit(
            category="perception",
            event="perception.region",
            status="blocked" if window.is_blacklisted else "ok",
            window_title=window.title,
            app_name=window.app_name,
            summary=f"Region query ({bbox.width}x{bbox.height}) in {elapsed:.1f} ms",
            duration_ms=elapsed,
        )
        return {"answer": answer, "window": window.model_dump(mode="json"), "elapsed_ms": round(elapsed, 2)}

    async def capture_screen(self, max_dim: int = 1280, show_grid: bool = True) -> dict[str, Any]:
        raw_win = await self.platform.accessibility.get_active_window_context()
        win = self.safety.annotate_window(raw_win)
        if win.is_blacklisted:
            return {"ok": False, "error": win.blacklist_reason or "Window is blacklisted."}
        b64, w, h, ox, oy, sx, sy = await self.platform.capture.capture_base64(
            bbox=None, max_dim=max(320, min(1920, int(max_dim))), fmt="JPEG"
        )
        if show_grid and b64:
            try:
                import base64
                from io import BytesIO
                from PIL import Image, ImageDraw

                img = Image.open(BytesIO(base64.b64decode(b64))).convert("RGBA")
                overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)
                iw, ih = img.size
                for step in range(100, 1000, 100):
                    gx = int(round(iw * step / 1000.0))
                    gy = int(round(ih * step / 1000.0))
                    draw.line([(gx, 0), (gx, ih)], fill=(0, 255, 255, 70), width=1)
                    draw.line([(0, gy), (iw, gy)], fill=(0, 255, 255, 70), width=1)
                    draw.rectangle([gx + 2, 2, gx + 30, 16], fill=(0, 0, 0, 170))
                    draw.text((gx + 4, 3), str(step), fill=(0, 255, 255, 255))
                    draw.rectangle([2, gy + 2, 30, gy + 16], fill=(0, 0, 0, 170))
                    draw.text((4, gy + 3), str(step), fill=(0, 255, 255, 255))
                out = Image.alpha_composite(img, overlay).convert("RGB")
                buf = BytesIO()
                out.save(buf, format="JPEG", quality=85)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                pass
        return {
            "ok": True, "image_b64": b64, "mime_type": "image/jpeg",
            "width": w, "height": h, "window": win.title,
        }

    async def visual_step(self, goal: str, execute: bool = True) -> dict[str, Any]:
        """Use the local VLM to observe the screen for a goal, plan 0..1000 actions, and optionally execute them."""
        t0 = time.perf_counter()
        raw_win = await self.platform.accessibility.get_active_window_context()
        win = self.safety.annotate_window(raw_win)
        if win.is_blacklisted:
            return {"ok": False, "status": "blocked", "error": win.blacklist_reason or "Window is blacklisted."}

        self._sync_companion(CompanionMood.THINKING, f"Visual: {goal[:18]}")
        b64, img_w, img_h, ox, oy, sx, sy = await self.platform.capture.capture_base64(
            bbox=None, max_dim=min(1280, self.config.vlm.max_image_dim), fmt="JPEG"
        )
        full_w = img_w * sx
        full_h = img_h * sy

        plan = await self.vlm.plan_visual_step(self.config.vlm, b64, goal)
        raw_actions = plan.get("actions") if isinstance(plan.get("actions"), list) else []
        executed: list[dict[str, Any]] = []

        def _norm_to_px(pt: Any) -> tuple[int | None, int | None]:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                nx, ny = float(pt[0]), float(pt[1])
                return int(round(ox + (nx / 1000.0) * full_w)), int(round(oy + (ny / 1000.0) * full_h))
            return None, None

        if execute and raw_actions:
            for idx, act in enumerate(raw_actions[:4]):
                if not isinstance(act, dict):
                    continue
                act_name = str(act.get("action") or "").strip().lower()
                try:
                    act_type = ActionType(act_name)
                except ValueError:
                    continue
                px, py = _norm_to_px(act.get("point_2d") or act.get("point"))
                tx, ty = _norm_to_px(act.get("to_point_2d") or act.get("to_point"))
                req = ActionRequest(
                    action=act_type,
                    x=px,
                    y=py,
                    to_x=tx,
                    to_y=ty,
                    text=act.get("text"),
                    keys=list(act.get("keys") or []),
                    delta_y=int(act.get("delta_y") or 0),
                    preview_overlay=False,
                    label=f"vlm:{act_name}",
                )
                res = await self.execute_action(req)
                executed.append({
                    "action": act_name,
                    "ok": res.ok,
                    "status": res.status,
                    "x": res.target_x,
                    "y": res.target_y,
                    "message": res.message,
                })
                if not res.ok:
                    break
                if idx < len(raw_actions) - 1:
                    await asyncio.sleep(0.16)

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        self._sync_companion(CompanionMood.IDLE, "Ready", auto_idle_s=1.8)
        await self._record_audit(
            category="perception",
            event="perception.visual_step",
            status="ok",
            window_title=win.title,
            app_name=win.app_name,
            summary=f"visual_step '{goal[:40]}' -> {len(executed)} action(s) in {elapsed:.0f} ms",
            duration_ms=elapsed,
            details={"goal": goal, "plan": plan, "executed": executed},
        )
        return {
            "ok": True,
            "window": win.title,
            "observation": plan.get("observation", ""),
            "reasoning": plan.get("reasoning", ""),
            "executed": executed,
            "elapsed_ms": elapsed,
        }

    async def describe_screen(self, prompt: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._sync_companion(CompanionMood.THINKING, "Reading screen...")
        answer, window, browser_tabs = await self.perception.describe_screen(self.config, prompt)
        elapsed = (time.perf_counter() - t0) * 1000.0
        self._sync_companion(
            CompanionMood.BLOCKED if window.is_blacklisted else CompanionMood.IDLE,
            "Blocked" if window.is_blacklisted else "Ready",
            auto_idle_s=1.8,
        )
        tab_note = f" (+{len(browser_tabs)} browser tabs)" if browser_tabs else ""
        await self._record_audit(
            category="perception",
            event="perception.describe",
            status="blocked" if window.is_blacklisted else "ok",
            window_title=window.title,
            app_name=window.app_name,
            summary=f"VLM screen description in {elapsed:.1f} ms{tab_note}",
            duration_ms=elapsed,
        )
        result: dict[str, Any] = {
            "answer": answer,
            "window": window.model_dump(mode="json"),
            "elapsed_ms": round(elapsed, 2),
        }
        if browser_tabs:
            result["browser_tabs"] = browser_tabs
        return result

    async def show_overlay(
        self,
        label: str,
        element_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int = 0,
        height: int = 0,
        style: str = "box",
        color: str | None = None,
        duration_ms: int | None = None,
        target: str | None = None,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> OverlayAnnotation:
        bbox: BBox | None = None
        point: tuple[int, int] | None = None

        if element_id:
            cached = self.perception.get_cached_element(element_id)
            if cached is None:
                raise ValueError(f"Unknown element_id '{element_id}'. Run get_screen_state first.")
            bbox = cached.bbox
            point = (cached.bbox.cx, cached.bbox.cy)
        elif x is not None and y is not None:
            if width > 0 and height > 0:
                bbox = BBox(x=x, y=y, width=width, height=height)
                point = (bbox.cx, bbox.cy)
            else:
                point = (x, y)
        elif target:
            el, _ = await self.find_element(target=target, mode=mode)
            if el is None:
                raise ValueError(f"Could not locate target '{target}' on screen.")
            bbox = el.bbox
            point = (el.bbox.cx, el.bbox.cy)
        else:
            raise ValueError("Provide element_id, target, or x/y coordinates.")

        ann = OverlayAnnotation(
            bbox=bbox,
            point=point,
            label=label,
            style=style,
            color=color or self.config.overlay.tree_color,
            duration_ms=duration_ms or self.config.overlay.default_duration_ms,
        )
        if self.config.overlay.enabled:
            self.platform.overlay.show_annotation(ann)
        self._sync_companion(CompanionMood.GUIDING, label or "Guiding user", auto_idle_s=3.0)
        await self.events.publish("overlay.shown", ann.model_dump(mode="json"))
        await self._record_audit(
            category="overlay",
            event="overlay.shown",
            summary=f"Guide overlay '{label}' at {point}",
            details=ann.model_dump(mode="json"),
        )
        return ann

    async def clear_overlay(self, annotation_id: str | None = None) -> None:
        self.platform.overlay.clear_annotations(annotation_id=annotation_id)
        self._sync_companion(CompanionMood.IDLE, "Ready")
        await self.events.publish("overlay.cleared", {"annotation_id": annotation_id})

    async def annotate_screen(
        self,
        items: list[dict[str, Any]],
        coord_space: str = "pixel",
        clear_existing: bool = False,
    ) -> dict[str, Any]:
        if clear_existing:
            self.platform.overlay.clear_annotations()

        use_norm = coord_space.strip().lower() == "norm1000"
        sw, sh = 1920, 1080
        if use_norm:
            try:
                diff = await self.platform.capture.compute_diff()
                if diff.screen_width > 0 and diff.screen_height > 0:
                    sw, sh = diff.screen_width, diff.screen_height
            except Exception:
                pass

        def _sx(val: float) -> int:
            return int(round(val * sw / 1000.0)) if use_norm else int(round(val))

        def _sy(val: float) -> int:
            return int(round(val * sh / 1000.0)) if use_norm else int(round(val))

        created: list[OverlayAnnotation] = []
        unmatched_targets: list[str] = []
        for raw in items:
            style = str(raw.get("style", "box")).lower()
            el_id = raw.get("element_id")
            target_query = str(raw.get("target") or "").strip()
            item_mode_raw = str(raw.get("mode") or "auto").strip().lower()
            try:
                item_mode = PerceptionMode(item_mode_raw)
            except ValueError:
                item_mode = PerceptionMode.AUTO

            bbox: BBox | None = None
            point: tuple[int, int] | None = None

            if el_id:
                cached = self.perception.get_cached_element(str(el_id))
                if cached is not None:
                    bbox = cached.bbox
                    point = (cached.bbox.cx, cached.bbox.cy)

            rx = raw.get("x")
            ry = raw.get("y")
            rw = int(raw.get("width") or 0)
            rh = int(raw.get("height") or 0)
            if rx is not None and ry is not None:
                px, py = _sx(float(rx)), _sy(float(ry))
                if rw > 0 and rh > 0:
                    pw = _sx(float(rw)) if use_norm else rw
                    ph = _sy(float(rh)) if use_norm else rh
                    bbox = BBox(x=px, y=py, width=max(1, pw), height=max(1, ph))
                    point = (bbox.cx, bbox.cy)
                else:
                    point = (px, py)

            raw_from = raw.get("arrow_from")
            arrow_from: tuple[int, int] | None = None
            if isinstance(raw_from, (list, tuple)) and len(raw_from) == 2:
                arrow_from = (_sx(float(raw_from[0])), _sy(float(raw_from[1])))

            raw_pts = raw.get("points") or []
            pts = [
                (_sx(float(pt[0])), _sy(float(pt[1])))
                for pt in raw_pts
                if isinstance(pt, (list, tuple)) and len(pt) == 2
            ]

            if target_query and bbox is None and point is None and not pts:
                el, _ = await self.find_element(target=target_query, mode=item_mode)
                if el is None:
                    unmatched_targets.append(target_query)
                    continue
                bbox = el.bbox
                point = (el.bbox.cx, el.bbox.cy)

            if bbox is None and point is None and not pts:
                unmatched_targets.append(target_query or str(raw.get("label") or style))
                continue

            ann = OverlayAnnotation(
                bbox=bbox,
                point=point,
                label=str(raw.get("label", "")),
                title=str(raw.get("title", "")),
                style=style,
                color=str(raw.get("color") or self.config.overlay.tree_color),
                duration_ms=int(raw.get("duration_ms", self.config.overlay.default_duration_ms)),
                arrow_from=arrow_from,
                points=pts,
                opacity=float(raw.get("opacity", 0.9)),
                stroke_width=int(raw.get("stroke_width", 3)),
                font_size=int(raw.get("font_size", 14)),
            )
            created.append(ann)

        if self.config.overlay.enabled and created:
            self.platform.overlay.show_annotations(created)
        self._sync_companion(CompanionMood.GUIDING, f"Drew {len(created)} item(s)", auto_idle_s=3.0)
        payload = [ann.model_dump(mode="json") for ann in created]
        await self.events.publish(
            "overlay.annotated",
            {"annotations": payload, "unmatched_targets": unmatched_targets},
        )
        await self._record_audit(
            category="overlay",
            event="overlay.annotated",
            status="ok" if created else "warning",
            summary=f"Annotated screen with {len(created)} item(s)",
            details={
                "count": len(created),
                "annotations": payload,
                "unmatched_targets": unmatched_targets,
            },
        )
        return {
            "drawn": len(created),
            "annotations": payload,
            "unmatched_targets": unmatched_targets,
        }

    async def demo_cursor_showcase(self) -> dict[str, Any]:
        """Showcase Ghost Cursor glide, click ripple, and Keycap HUD without injecting OS input."""
        if not self.config.overlay.enabled:
            return {"shown": False}
        sw, sh = 1920, 1080
        try:
            diff = await self.platform.capture.compute_diff()
            if diff.screen_width > 0 and diff.screen_height > 0:
                sw, sh = diff.screen_width, diff.screen_height
        except Exception:
            pass
        self._sync_companion(CompanionMood.ACTING, "Ghost Cursor demo", auto_idle_s=2.4)
        self.platform.overlay.show_cursor_action(
            GhostCursorEvent(x=int(sw * 0.42), y=int(sh * 0.44), action="move", label="Gliding")
        )
        await asyncio.sleep(0.28)
        self.platform.overlay.show_cursor_action(
            GhostCursorEvent(x=int(sw * 0.54), y=int(sh * 0.48), action="click", label="Click Demo")
        )
        self.platform.overlay.show_keycap(
            KeycapEvent(keys=["ctrl", "k"], duration_ms=1800)
        )
        return {"shown": True}

    async def execute_action(self, request: ActionRequest) -> ActionResult:
        t0 = time.perf_counter()
        raw_window = await self.platform.accessibility.get_active_window_context()
        window = self.safety.annotate_window(raw_window)

        tx, ty = request.x, request.y
        to_x, to_y = request.to_x, request.to_y
        if request.coord_space.strip().lower() == "norm1000":
            try:
                diff = await self.platform.capture.compute_diff()
                sw = diff.screen_width or 1920
                sh = diff.screen_height or 1080
            except Exception:
                sw, sh = 1920, 1080
            if tx is not None: tx = int(round(tx * sw / 1000.0))
            if ty is not None: ty = int(round(ty * sh / 1000.0))
            if to_x is not None: to_x = int(round(to_x * sw / 1000.0))
            if to_y is not None: to_y = int(round(to_y * sh / 1000.0))
        target_bbox: BBox | None = None
        if request.element_id:
            cached = self.perception.get_cached_element(request.element_id)
            if cached is None:
                return ActionResult(
                    ok=False,
                    status="error",
                    message=f"Unknown element_id '{request.element_id}'. Inspect screen first.",
                    action=request.action,
                    window=window,
                )
            target_bbox = cached.bbox
            tx, ty = cached.bbox.cx, cached.bbox.cy

        if tx is None and ty is None and request.target:
            found, _ = await self.find_element(target=request.target)
            if (
                found is not None
                and not found.metadata.get("offscreen")
                and found.bbox.cx >= 0
                and found.bbox.cy >= 0
            ):
                target_bbox = found.bbox
                tx, ty = found.bbox.cx, found.bbox.cy

        allowed, status_code, reason = self.safety.check_action_allowed(window, request.action)
        if allowed and request.action == ActionType.HOTKEY:
            allowed, status_code, reason = self.safety.check_hotkey_allowed(window, request.keys)
        if not allowed:
            mood = CompanionMood.KILLED if status_code == "killed" else CompanionMood.BLOCKED
            self._sync_companion(mood, reason[:24], auto_idle_s=2.5)
            await self.events.publish(
                "action.blocked",
                {"action": request.action.value, "status": status_code, "reason": reason},
            )
            await self._record_audit(
                category="action",
                event="action.blocked",
                status="blocked" if status_code != "killed" else "warning",
                window_title=window.title,
                app_name=window.app_name,
                summary=f"Blocked {request.action.value}: {reason}",
                details={"request": request.model_dump(mode="json"), "status": status_code},
            )
            return ActionResult(
                ok=False,
                status=status_code,
                message=reason,
                action=request.action,
                target_x=tx,
                target_y=ty,
                window=window,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        # Optional pre-action visual preview on screen.
        if request.preview_overlay and self.config.overlay.enabled and (tx is not None and ty is not None):
            preview = OverlayAnnotation(
                bbox=target_bbox,
                point=(tx, ty),
                label=request.label or f"{request.action.value}",
                style="arrow" if target_bbox else "pulse",
                color=self.config.overlay.act_color,
                duration_ms=1200,
            )
            self.platform.overlay.show_annotation(preview)
            if self.config.safety.preview_before_act_ms > 0:
                await asyncio.sleep(self.config.safety.preview_before_act_ms / 1000.0)

        # Re-check kill-switch right before input injection!
        if self.safety.is_killed:
            return ActionResult(
                ok=False,
                status="killed",
                message="Aborted by emergency kill-switch.",
                action=request.action,
                target_x=tx,
                target_y=ty,
                window=window,
            )

        pre_snap = (
            await self.verifier.capture_pre(tx, ty)
            if self.config.safety.require_verification
            else None
        )
        if pre_snap is not None and request.action == ActionType.TYPE and tx is None and ty is None:
            pre_snap.region_bytes = b"type"
        if request.action == ActionType.TYPE:
            status_msg = f"Typing {len(request.text or '')} chars"
        elif request.action == ActionType.HOTKEY and request.keys:
            status_msg = f"Hotkey {'+'.join(request.keys)}"[:28]
        elif tx is not None and ty is not None:
            status_msg = f"{request.action.value.title()} ({tx},{ty})"
        else:
            status_msg = f"{request.action.value}..."
        self._sync_companion(CompanionMood.ACTING, status_msg)

        if self.config.overlay.enabled:
            if (
                self.config.companion.show_ghost_cursor
                and tx is not None
                and ty is not None
                and request.action
                in {
                    ActionType.CLICK,
                    ActionType.DOUBLE_CLICK,
                    ActionType.RIGHT_CLICK,
                    ActionType.MOVE,
                    ActionType.DRAG,
                    ActionType.SCROLL,
                }
            ):
                self.platform.overlay.show_cursor_action(
                    GhostCursorEvent(
                        x=tx,
                        y=ty,
                        to_x=to_x,
                        to_y=to_y,
                        action=request.action.value,
                        label="" if request.action == ActionType.MOVE else request.label,
                        delta_y=request.delta_y,
                    )
                )
            if self.config.companion.show_keycap_hud:
                if request.action == ActionType.HOTKEY and request.keys:
                    self.platform.overlay.show_keycap(KeycapEvent(keys=list(request.keys)))
                elif request.action == ActionType.TYPE and request.text:
                    self.platform.overlay.show_keycap(KeycapEvent(text=request.text[:40]))

        try:
            self.platform.kill_switch.begin_action_guard(
                tx, ty, end_x=request.to_x, end_y=request.to_y
            )
        except TypeError:
            self.platform.kill_switch.begin_action_guard(tx, ty)
        try:
            await self.platform.input.execute(
                action=request.action,
                x=tx,
                y=ty,
                to_x=to_x,
                to_y=to_y,
                text=request.text,
                keys=request.keys,
                delta_y=request.delta_y,
            )
        except ValueError as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._sync_companion(CompanionMood.BLOCKED, "Invalid input", auto_idle_s=2.0)
            await self._record_audit(
                category="action",
                event="action.error",
                status="error",
                window_title=window.title,
                app_name=window.app_name,
                summary=f"Action {request.action.value} failed: {exc}",
                duration_ms=elapsed_ms,
                details={"request": request.model_dump(mode="json"), "error": str(exc)},
            )
            return ActionResult(
                ok=False,
                status="error",
                message=str(exc),
                action=request.action,
                target_x=tx,
                target_y=ty,
                window=window,
                elapsed_ms=elapsed_ms,
            )
        finally:
            self.platform.kill_switch.end_action_guard()

        verification: ActionVerification | None = None
        if pre_snap is not None:
            verification = await self.verifier.verify_post(pre_snap)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._sync_companion(CompanionMood.IDLE, "Done", auto_idle_s=1.8)

        action_desc = (
            f"Executed hotkey {request.keys}"
            if request.action == ActionType.HOTKEY and request.keys
            else f"Executed {request.action.value}"
        )
        res = ActionResult(
            ok=True,
            status="executed",
            message=action_desc
            + (f" at ({tx}, {ty})" if tx is not None and ty is not None else ""),
            action=request.action,
            target_x=tx,
            target_y=ty,
            window=window,
            verification=verification,
            elapsed_ms=elapsed_ms,
        )
        if verification is not None and verification.revealed_controls:
            parts: list[str] = []
            for ctl in verification.revealed_controls[:8]:
                if not isinstance(ctl, dict):
                    continue
                bits = [str(ctl.get("role") or "control")]
                if ctl.get("name"):
                    bits.append(f"'{ctl['name']}'")
                if ctl.get("value") not in (None, ""):
                    bits.append(f"value={ctl['value']}")
                if ctl.get("center") is not None:
                    bits.append(f"center={ctl['center']}")
                parts.append(" ".join(bits))
            if parts:
                res.message += " Revealed controls: " + "; ".join(parts) + "."
        await self.events.publish("action.executed", res.model_dump(mode="json"))
        await self._record_audit(
            category="action",
            event="action.executed",
            status="ok",
            window_title=window.title,
            app_name=window.app_name,
            summary=res.message
            + (
                f" [verified={verification.verified}, diff={verification.diff_ratio:.3f}]"
                if verification
                else ""
            ),
            duration_ms=elapsed_ms,
            details=res.model_dump(mode="json"),
        )
        return res

    async def list_windows(self) -> list[WindowInfo]:
        wins = await self.platform.windows.list_windows()
        annotated: list[WindowInfo] = []
        for w in wins:
            ctx = WindowContext(
                title=w.title,
                app_name=w.app_name,
                pid=w.pid,
                hwnd=w.hwnd,
                class_name=w.class_name,
            )
            blocked, _ = self.safety.check_window_blacklist(ctx)
            annotated.append(
                w.model_copy(update={"is_blacklisted": blocked, "title": "[REDACTED]" if blocked else w.title})
            )
        return annotated

    async def control_window(self, request: WindowActionRequest) -> WindowActionResult:
        t0 = time.perf_counter()
        raw_ctx = await self.platform.accessibility.get_active_window_context()
        target_ctx = raw_ctx
        if request.target:
            q = request.target.strip().lower()
            for w in await self.platform.windows.list_windows():
                if q in w.app_name.lower() or q in w.title.lower():
                    target_ctx = WindowContext(
                        title=w.title,
                        app_name=w.app_name,
                        pid=w.pid,
                        hwnd=w.hwnd,
                        class_name=w.class_name,
                    )
                    break

        allowed, status_code, reason = self.safety.check_mutation_allowed(
            target_ctx, f"window:{request.action.value}", confirmed=request.confirmed
        )
        if not allowed:
            mood = CompanionMood.KILLED if status_code == "killed" else CompanionMood.BLOCKED
            self._sync_companion(mood, reason[:24], auto_idle_s=2.5)
            await self._record_audit(
                category="action",
                event="window.blocked",
                status="blocked" if status_code != "killed" else "warning",
                window_title=target_ctx.title,
                app_name=target_ctx.app_name,
                summary=f"Blocked window {request.action.value}: {reason}",
            )
            return WindowActionResult(
                ok=False,
                status=status_code,
                message=reason,
                action=request.action,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        self._sync_companion(CompanionMood.ACTING, f"Window {request.action.value}...")
        ok, msg, updated_win = await self.platform.windows.control_window(
            request.action, request.target
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._sync_companion(
            CompanionMood.IDLE if ok else CompanionMood.BLOCKED,
            msg[:24] if ok else "Window not found",
            auto_idle_s=1.8,
        )
        res = WindowActionResult(
            ok=ok,
            status="executed" if ok else "not_found",
            message=msg,
            action=request.action,
            window=updated_win,
            elapsed_ms=elapsed_ms,
        )
        await self.events.publish("window.controlled", res.model_dump(mode="json"))
        await self._record_audit(
            category="action",
            event="window.controlled",
            status="ok" if ok else "warning",
            window_title=updated_win.title if updated_win else target_ctx.title,
            app_name=updated_win.app_name if updated_win else target_ctx.app_name,
            summary=msg,
            duration_ms=elapsed_ms,
        )
        return res

    async def launch_or_open(self, target: str, kind: str = "auto") -> dict[str, Any]:
        t0 = time.perf_counter()
        allowed, status_code, reason = self.safety.check_mutation_allowed(
            None, f"launch:{target}"
        )
        if not allowed:
            self._sync_companion(
                CompanionMood.KILLED if status_code == "killed" else CompanionMood.BLOCKED,
                reason[:24],
                auto_idle_s=2.5,
            )
            await self._record_audit(
                category="action",
                event="launch.blocked",
                status="blocked" if status_code != "killed" else "warning",
                summary=f"Blocked launch '{target}': {reason}",
            )
            return {"ok": False, "status": status_code, "message": reason}

        self._sync_companion(CompanionMood.ACTING, f"Opening {target[:16]}...")
        ok, msg = await self.platform.windows.launch_or_open(target, kind)
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        self._sync_companion(CompanionMood.IDLE, "Opened" if ok else "Failed", auto_idle_s=1.8)
        await self._record_audit(
            category="action",
            event="launch.executed",
            status="ok" if ok else "error",
            summary=msg,
            duration_ms=elapsed,
        )
        return {"ok": ok, "status": "executed" if ok else "error", "message": msg, "elapsed_ms": elapsed}

    async def clipboard_action(self, action: str = "read", text: str | None = None) -> dict[str, Any]:
        act = action.strip().lower()
        raw_win = await self.platform.accessibility.get_active_window_context()
        win = self.safety.annotate_window(raw_win)
        if act == "read":
            if win.is_blacklisted:
                return {"ok": False, "status": "blocked", "message": f"Blocked: {win.blacklist_reason}", "text": ""}
            content = await self.platform.windows.read_clipboard()
            return {"ok": True, "status": "ok", "text": content}

        if act == "write":
            allowed, status_code, reason = self.safety.check_mutation_allowed(win, "clipboard:write")
            if not allowed:
                return {"ok": False, "status": status_code, "message": reason}
            await self.platform.windows.write_clipboard(text or "")
            await self._record_audit(
                category="action",
                event="clipboard.write",
                summary=f"Wrote {len(text or '')} chars to clipboard",
            )
            return {"ok": True, "status": "executed", "message": "Clipboard updated."}

        return {"ok": False, "status": "error", "message": f"Unsupported clipboard action '{action}'."}

    async def click_target(
        self,
        target: str,
        action: ActionType = ActionType.CLICK,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> ActionResult:
        el, res = await self.find_element(target=target, mode=mode)
        if res.window.is_blacklisted:
            reason = res.window.blacklist_reason or "Window is blacklisted."
            await self._record_audit(
                category="action",
                event="action.click_target",
                status="blocked",
                window_title=res.window.title,
                app_name=res.window.app_name,
                summary=f"Blocked click_target '{target}': {reason}",
                details={"target": target, "action": action.value},
            )
            return ActionResult(
                ok=False,
                status="blocked",
                message=reason,
                action=action,
                window=res.window,
            )
        if el is None:
            samples: list[str] = []
            for item in res.elements:
                label = item.name.strip()
                if label and label not in samples:
                    samples.append(label)
                    if len(samples) >= 5:
                        break
            win_label = res.window.title or res.window.app_name or "active window"
            sample_hint = f" Visible examples: {', '.join(samples)}." if samples else ""
            ranked = self.perception.rank_candidates(res, target, limit=6)
            cands = [el for sc, el in ranked if sc > 0.0]
            if not cands:
                cands = [
                    el for el in (list(res.elements) + list(res.vlm_elements)) if el.name.strip()
                ][:6]
            cand_hint = ""
            if cands:
                cand_hint = " Candidates: " + "; ".join(
                    f"[id={c.id} role={c.role} name='{c.name.strip()[:40]}' center=({c.bbox.cx},{c.bbox.cy})]"
                    for c in cands
                ) + ". Retry with element_id."
            msg = f"Could not find UI element '{target}' in '{win_label}'.{sample_hint}{cand_hint}"
            await self._record_audit(
                category="action",
                event="action.click_target",
                status="warning",
                window_title=res.window.title,
                app_name=res.window.app_name,
                summary=f"Target '{target}' not found in '{win_label}'",
                details={
                    "target": target,
                    "action": action.value,
                    "samples": samples,
                    "fallback_reason": res.fallback_reason,
                },
            )
            return ActionResult(
                ok=False,
                status="not_found",
                message=msg,
                action=action,
                window=res.window,
            )
        wb = res.window.bbox
        offscreen = (
            bool(el.metadata.get("offscreen"))
            or el.bbox.cx < 0
            or el.bbox.cy < 0
            or (wb is not None and (el.bbox.cx < wb.x or el.bbox.cx > wb.x2))
        )
        if offscreen:
            await self._record_audit(
                category="action",
                event="action.click_target",
                status="warning",
                window_title=res.window.title,
                app_name=res.window.app_name,
                summary=f"Target '{target}' is offscreen at ({el.bbox.cx}, {el.bbox.cy})",
                details={
                    "target": target,
                    "action": action.value,
                    "element_id": el.id,
                    "center": [el.bbox.cx, el.bbox.cy],
                },
            )
            return ActionResult(
                ok=False,
                status="offscreen",
                message=(
                    "Element '" + (el.name or target) + "' is offscreen at (" + str(el.bbox.cx) + ", " + str(el.bbox.cy) + "). Do NOT scroll; open the tab search menu (click 'Search and manage tabs'), type a short keyword from the tab title, then press down and enter."
                ),
                action=action,
                target_x=el.bbox.cx,
                target_y=el.bbox.cy,
                window=res.window,
            )
        return await self.execute_action(
            ActionRequest(
                action=action,
                element_id=el.id,
                label=f"{action.value}: {el.name or target}",
            )
        )

    async def type_into(
        self,
        text: str,
        target: str | None = None,
        press_enter: bool = False,
        clear_first: bool = False,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> ActionResult:
        if target:
            focus_res = await self.click_target(target=target, action=ActionType.CLICK, mode=mode)
            if not focus_res.ok:
                return focus_res
            await asyncio.sleep(0.08)

        if clear_first:
            sel = await self.execute_action(
                ActionRequest(action=ActionType.HOTKEY, keys=["ctrl", "a"], preview_overlay=False)
            )
            if not sel.ok:
                return sel
            await self.execute_action(
                ActionRequest(action=ActionType.HOTKEY, keys=["backspace"], preview_overlay=False)
            )

        res = await self.execute_action(
            ActionRequest(action=ActionType.TYPE, text=text, preview_overlay=False)
        )
        if res.ok and press_enter:
            await asyncio.sleep(0.05)
            await self.execute_action(
                ActionRequest(action=ActionType.HOTKEY, keys=["enter"], preview_overlay=False)
            )
        return res
