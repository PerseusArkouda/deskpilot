from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from deskpilot_core.config import DeskPilotConfig
from deskpilot_core.models import VoiceState
from deskpilot_voice.audio import AudioInputStream
from deskpilot_voice.backends.base import VoiceCallbacks
from deskpilot_voice.stt import STTService
from deskpilot_voice.tools import DEFAULT_VOICE_SYSTEM_PROMPT, DeskPilotToolRegistry
from deskpilot_voice.tts import TTSService

logger = logging.getLogger("deskpilot.voice.local_llm")


class LocalLlmVoiceBackend:
    """100% private offline voice loop: Local STT -> OpenAI-compatible Local LLM (+15 tools) -> TTS."""

    name = "local_llm"

    def __init__(
        self,
        tool_registry: DeskPilotToolRegistry,
        stt: STTService | None = None,
        tts: TTSService | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._tools = tool_registry
        self._stt = stt or STTService()
        self._tts = tts or TTSService()
        self._transport = transport
        self._config: DeskPilotConfig | None = None
        self._callbacks: VoiceCallbacks | None = None
        self._mic: AudioInputStream | None = None
        self._pcm_buf = bytearray()
        self._listening = False
        self._history: list[dict[str, Any]] = []

    async def start(self, config: DeskPilotConfig, callbacks: VoiceCallbacks) -> None:
        self._config = config
        self._callbacks = callbacks
        sys_prompt = (config.voice.system_prompt or "").strip() or DEFAULT_VOICE_SYSTEM_PROMPT
        self._history = [{"role": "system", "content": sys_prompt}]
        self._mic = AudioInputStream(
            on_chunk=self._on_mic_chunk,
            device=config.voice.input_device,
            sample_rate=16000,
            blocksize=1600,
        )
        self._mic.start()
        model = (config.voice.local_llm_model or config.vlm.model).strip()
        callbacks.on_state(VoiceState.IDLE, f"Local ready ({model})")

    def _on_mic_chunk(self, chunk: bytes, level: float) -> None:
        if not self._listening or not self._callbacks:
            return
        self._pcm_buf.extend(chunk)
        self._callbacks.on_audio_level(level)

    async def stop(self) -> None:
        self._listening = False
        if self._mic:
            self._mic.stop()
            self._mic = None
        await self.interrupt()

    async def start_listening(self) -> None:
        await self.interrupt()
        self._pcm_buf.clear()
        self._listening = True
        if self._callbacks:
            self._callbacks.on_state(VoiceState.LISTENING, "Listening...")

    async def stop_listening(self) -> None:
        self._listening = False
        if self._config is None or self._callbacks is None:
            return
        self._callbacks.on_audio_level(0.0)
        raw = bytes(self._pcm_buf)
        self._pcm_buf.clear()
        if len(raw) < 640:
            self._callbacks.on_state(VoiceState.IDLE, "Ready")
            return

        self._callbacks.on_state(VoiceState.THINKING, "Transcribing...")
        try:
            text = await self._stt.transcribe_pcm16(raw, self._config.voice)
        except Exception as exc:
            self._callbacks.on_error(str(exc))
            self._callbacks.on_state(VoiceState.ERROR, "STT error")
            return

        if not text:
            self._callbacks.on_state(VoiceState.IDLE, "Ready")
            return
        await self.send_text(text)

    async def send_text(self, text: str) -> None:
        if self._config is None or self._callbacks is None:
            return
        cleaned = text.strip()
        if not cleaned:
            return

        vcfg = self._config.voice
        base_url = (vcfg.local_llm_base_url or self._config.vlm.base_url).strip().rstrip("/")
        model = (vcfg.local_llm_model or self._config.vlm.model).strip()
        api_key = (vcfg.local_llm_api_key or self._config.vlm.api_key).strip()
        url = f"{base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        self._callbacks.on_transcript("user", cleaned)
        self._callbacks.on_state(VoiceState.THINKING, "Thinking locally...")

        self._history.append({"role": "user", "content": cleaned})
        if len(self._history) > 19:
            self._history = [self._history[0], *self._history[-16:]]

        openai_tools = self._tools.to_openai_tools()
        reply_text = ""

        try:
            async with httpx.AsyncClient(
                timeout=max(10.0, float(self._config.vlm.timeout_s)),
                transport=self._transport,
            ) as client:
                for _round in range(5):
                    payload: dict[str, Any] = {
                        "model": model,
                        "messages": self._history,
                        "tools": openai_tools,
                        "temperature": 0.2,
                        "max_tokens": 512,
                    }
                    resp = await client.post(url, json=payload, headers=headers)
                    resp.raise_for_status()
                    data = resp.json()
                    choices = data.get("choices") or []
                    if not choices:
                        break
                    msg = choices[0].get("message") or {}
                    tool_calls = msg.get("tool_calls") or []
                    self._history.append(msg)

                    if not tool_calls:
                        reply_text = str(msg.get("content") or "").strip()
                        break

                    for tc in tool_calls:
                        fn = tc.get("function") or {}
                        fn_name = str(fn.get("name") or "")
                        raw_args = fn.get("arguments") or "{}"
                        try:
                            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                        except Exception:
                            args = {}
                        self._callbacks.on_transcript("tool", f"{fn_name}({args})")
                        tool_res = await self._tools.execute(fn_name, args)
                        self._history.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.get("id") or fn_name,
                                "content": json.dumps(tool_res, ensure_ascii=False)[:6000],
                            }
                        )
        except Exception as exc:
            self._callbacks.on_error(f"Local LLM error: {exc}")
            self._callbacks.on_state(VoiceState.ERROR, "Local LLM error")
            return

        if not reply_text:
            reply_text = "Done."
        self._callbacks.on_transcript("assistant", reply_text)
        self._callbacks.on_state(VoiceState.SPEAKING, "Speaking...")
        try:
            await self._tts.speak(reply_text, vcfg, on_level=self._callbacks.on_audio_level)
        finally:
            self._callbacks.on_audio_level(0.0)
            self._callbacks.on_state(VoiceState.IDLE, f"Local ready ({model})")

    async def interrupt(self) -> None:
        await self._tts.stop()
        if self._callbacks:
            self._callbacks.on_audio_level(0.0)
            self._callbacks.on_state(VoiceState.IDLE, "Ready")
