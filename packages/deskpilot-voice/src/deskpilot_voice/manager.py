from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable

from deskpilot_core.config import DeskPilotConfig
from deskpilot_core.models import (
    CompanionMood,
    VoiceState,
    VoiceStatus,
    VoiceTranscriptItem,
)
from deskpilot_perception.service import DeskPilotService
from deskpilot_voice.audio import AudioIO, AudioOutputStream, generate_chime_pcm16
from deskpilot_voice.backends.base import VoiceBackend, VoiceCallbacks
from deskpilot_voice.backends.cli_bridge import (
    SubscriptionCliVoiceBackend,
    detect_installed_clis,
    launch_cli_login,
)
from deskpilot_voice.backends.gemini_live import GeminiLiveVoiceBackend
from deskpilot_voice.backends.local_llm import LocalLlmVoiceBackend
from deskpilot_voice.hotkeys import PushToTalkMonitor
from deskpilot_voice.stt import STTService
from deskpilot_voice.tools import DeskPilotToolRegistry
from deskpilot_voice.tts import TTSService

logger = logging.getLogger("deskpilot.voice.manager")


class VoiceManager:
    """High-level lifecycle, hotkeys, Orb sync, and backend router for DeskPilot Voice Companion."""

    def __init__(
        self,
        service: DeskPilotService,
        backend_factories: dict[str, Callable[[], VoiceBackend]] | None = None,
    ) -> None:
        self._service = service
        self._tools = DeskPilotToolRegistry(service)
        self._stt = STTService()
        self._tts = TTSService()
        self._backend_factories: dict[str, Callable[[], VoiceBackend]] = backend_factories or {
            "gemini_live": lambda: GeminiLiveVoiceBackend(self._tools),
            "subscription_cli": lambda: SubscriptionCliVoiceBackend(stt=self._stt, tts=self._tts),
            "local_llm": lambda: LocalLlmVoiceBackend(self._tools, stt=self._stt, tts=self._tts),
        }

        self._backend: VoiceBackend | None = None
        self._running = False
        self._state = VoiceState.OFF
        self._audio_level = 0.0
        self._ptt_active = False
        self._error: str | None = None
        self._transcript: list[VoiceTranscriptItem] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._last_activity = time.monotonic()
        self._last_level_emit = 0.0
        self._watchdog_task: asyncio.Task[None] | None = None

        self._ptt_monitor = PushToTalkMonitor(
            hotkey=service.config.voice.ptt_hotkey,
            on_press=self._cb_ptt_press,
            on_release=self._cb_ptt_release,
        )

    def status(self) -> VoiceStatus:
        vcfg = self._service.config.voice
        return VoiceStatus(
            enabled=vcfg.enabled,
            running=self._running,
            state=self._state,
            backend=vcfg.backend,
            activation_mode=vcfg.activation_mode,
            audio_level=round(self._audio_level, 3),
            ptt_active=self._ptt_active,
            error=self._error,
            transcript=list(self._transcript),
        )

    def capabilities(self, force_refresh: bool = False) -> dict[str, Any]:
        vcfg = self._service.config.voice
        return {
            "audio_available": AudioIO.is_available(),
            "devices": AudioIO.list_devices(),
            "clis": detect_installed_clis(force_refresh=force_refresh),
            "stt": self._stt.detect_capabilities(vcfg),
            "tts": self._tts.detect_capabilities(vcfg),
            "tools_count": len(self._tools.tool_names),
        }

    async def start(self) -> VoiceStatus:
        self._loop = asyncio.get_running_loop()
        if self._running:
            return self.status()

        vcfg = self._service.config.voice
        factory = self._backend_factories.get(vcfg.backend)
        if factory is None:
            raise ValueError(f"Unsupported voice backend: {vcfg.backend}")

        self._error = None
        backend = factory()
        callbacks = VoiceCallbacks(
            on_state=self._on_backend_state,
            on_transcript=self._on_backend_transcript,
            on_audio_level=self._on_backend_level,
            on_error=self._on_backend_error,
        )
        try:
            await backend.start(self._service.config, callbacks)
        except Exception as exc:
            self._error = str(exc)
            self._state = VoiceState.ERROR
            self._running = False
            self._publish_status()
            raise

        self._backend = backend
        self._running = True
        self._last_activity = time.monotonic()
        self._ptt_monitor.update_hotkey(vcfg.ptt_hotkey)
        self._ptt_monitor.start()

        if vcfg.activation_mode == "continuous":
            self._ptt_active = True
            self._watchdog_task = asyncio.create_task(
                self._auto_sleep_watchdog(), name="deskpilot-voice-watchdog"
            )
        else:
            self._ptt_active = False

        self._publish_status()
        await self._service._record_audit(
            category="system",
            event="voice.started",
            summary=f"Voice Companion started ({vcfg.backend} / {vcfg.activation_mode})",
        )
        return self.status()

    async def stop(self) -> VoiceStatus:
        self._ptt_monitor.stop()
        if self._watchdog_task and not self._watchdog_task.done():
            self._watchdog_task.cancel()
        self._watchdog_task = None

        backend = self._backend
        self._backend = None
        self._running = False
        self._ptt_active = False
        self._audio_level = 0.0
        self._state = VoiceState.OFF

        if backend is not None:
            try:
                await backend.stop()
            except Exception as exc:
                logger.debug("Voice backend stop error: %s", exc)

        self._service.set_voice_companion_state(CompanionMood.IDLE, "Ready", 0.0)
        self._publish_status()
        return self.status()

    async def update_config(self, config: DeskPilotConfig) -> VoiceStatus:
        self._ptt_monitor.update_hotkey(config.voice.ptt_hotkey)
        if config.voice.enabled:
            if self._running:
                await self.stop()
            try:
                await self.start()
            except Exception:
                # Keep config saved even if e.g. API key not yet filled in.
                pass
        elif self._running:
            await self.stop()
        else:
            self._publish_status()
        return self.status()

    async def set_ptt(self, active: bool) -> VoiceStatus:
        if not self._running:
            await self.start()
        assert self._backend is not None
        self._last_activity = time.monotonic()
        if active and not self._ptt_active:
            self._ptt_active = True
            await self._backend.start_listening()
        elif not active and self._ptt_active:
            self._ptt_active = False
            await self._backend.stop_listening()
        self._publish_status()
        return self.status()

    async def toggle_listening(self) -> VoiceStatus:
        if not self._running:
            try:
                await self.start()
            except Exception as exc:
                self._error = str(exc)
                self._state = VoiceState.ERROR
                self._publish_status()
                return self.status()
            if self._service.config.voice.activation_mode != "continuous":
                return await self.set_ptt(True)
            return self.status()
        return await self.set_ptt(not self._ptt_active)

    async def send_text(self, text: str) -> VoiceStatus:
        if not self._running:
            await self.start()
        assert self._backend is not None
        self._last_activity = time.monotonic()
        await self._backend.send_text(text)
        return self.status()

    async def interrupt(self) -> VoiceStatus:
        if self._backend is not None:
            await self._backend.interrupt()
        self._audio_level = 0.0
        self._publish_status()
        return self.status()

    def open_cli_login(self, provider: str) -> dict[str, Any]:
        ok, message = launch_cli_login(provider)
        return {"ok": ok, "provider": provider, "message": message}

    async def test_audio(self) -> dict[str, Any]:
        caps = self.capabilities()
        chime_played = False
        if AudioIO.is_available():
            out = AudioOutputStream(device=self._service.config.voice.output_device, sample_rate=24000)
            if out.start():
                out.enqueue(generate_chime_pcm16(24000, 0.24))
                await asyncio.sleep(0.28)
                out.stop()
                chime_played = True
        return {
            "ok": bool(caps["audio_available"]),
            "chime_played": chime_played,
            "inputs": len(caps["devices"]["inputs"]),
            "outputs": len(caps["devices"]["outputs"]),
        }

    def _cb_ptt_press(self) -> None:
        if self._loop and self._loop.is_running():
            mode = self._service.config.voice.activation_mode
            if mode == "toggle":
                asyncio.run_coroutine_threadsafe(self.toggle_listening(), self._loop)
            else:
                asyncio.run_coroutine_threadsafe(self.set_ptt(True), self._loop)

    def _cb_ptt_release(self) -> None:
        if self._loop and self._loop.is_running():
            if self._service.config.voice.activation_mode == "push_to_talk":
                asyncio.run_coroutine_threadsafe(self.set_ptt(False), self._loop)

    async def _auto_sleep_watchdog(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(2.0)
                timeout_s = int(self._service.config.voice.auto_sleep_seconds or 0)
                if timeout_s <= 0:
                    continue
                if self._state == VoiceState.LISTENING and (time.monotonic() - self._last_activity) > timeout_s:
                    logger.info("Voice auto-sleep triggered after %ss inactivity", timeout_s)
                    if self._backend is not None:
                        await self._backend.stop_listening()
                    self._ptt_active = False
                    self._on_backend_state(VoiceState.IDLE, "Sleeping (click Orb)")
            except asyncio.CancelledError:
                return
            except Exception:
                continue

    def _on_backend_state(self, state: VoiceState, status_text: str) -> None:
        self._state = state
        self._last_activity = time.monotonic()
        mood_map = {
            VoiceState.OFF: CompanionMood.IDLE,
            VoiceState.IDLE: CompanionMood.IDLE,
            VoiceState.LISTENING: CompanionMood.LISTENING,
            VoiceState.THINKING: CompanionMood.THINKING,
            VoiceState.SPEAKING: CompanionMood.SPEAKING,
            VoiceState.ERROR: CompanionMood.BLOCKED,
        }
        mood = mood_map.get(state, CompanionMood.IDLE)
        self._run_on_loop(
            lambda: self._apply_state_on_loop(mood, status_text)
        )

    def _apply_state_on_loop(self, mood: CompanionMood, status_text: str) -> None:
        self._service.set_voice_companion_state(mood, status_text or "Ready", self._audio_level)
        self._publish_status_sync()

    def _on_backend_transcript(self, role: str, text: str) -> None:
        self._last_activity = time.monotonic()
        item = VoiceTranscriptItem(
            role=role,
            text=text,
            backend=self._service.config.voice.backend,
        )
        self._transcript.append(item)
        if len(self._transcript) > 60:
            self._transcript = self._transcript[-60:]
        self._run_on_loop(lambda: self._publish_transcript_sync(item))

    def _on_backend_level(self, level: float) -> None:
        clamped = max(0.0, min(1.0, float(level)))
        self._audio_level = clamped
        if clamped > 0.08:
            self._last_activity = time.monotonic()
        now = time.monotonic()
        if (now - self._last_level_emit) < 0.065 and clamped > 0.0:
            return
        self._last_level_emit = now
        self._run_on_loop(lambda: self._apply_level_on_loop(clamped))

    def _apply_level_on_loop(self, level: float) -> None:
        mood = (
            CompanionMood.SPEAKING
            if self._state == VoiceState.SPEAKING
            else (CompanionMood.LISTENING if self._state == VoiceState.LISTENING else CompanionMood.IDLE)
        )
        self._service.set_voice_companion_state(mood, "", level, emit_event=False)
        if self._loop and self._loop.is_running():
            self._loop.create_task(
                self._service.events.publish(
                    "voice.status",
                    self.status().model_dump(mode="json"),
                )
            )

    def _on_backend_error(self, message: str) -> None:
        self._error = message
        self._run_on_loop(self._publish_status_sync)

    def _run_on_loop(self, fn: Callable[[], None]) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            fn()
            return
        try:
            running = asyncio.get_running_loop()
            if running is loop:
                fn()
                return
        except RuntimeError:
            pass
        loop.call_soon_threadsafe(fn)

    def _publish_status(self) -> None:
        self._run_on_loop(self._publish_status_sync)

    def _publish_status_sync(self) -> None:
        if self._loop and self._loop.is_running():
            self._loop.create_task(
                self._service.events.publish("voice.status", self.status().model_dump(mode="json"))
            )

    def _publish_transcript_sync(self, item: VoiceTranscriptItem) -> None:
        if self._loop and self._loop.is_running():
            self._loop.create_task(
                self._service.events.publish("voice.transcript", item.model_dump(mode="json"))
            )
