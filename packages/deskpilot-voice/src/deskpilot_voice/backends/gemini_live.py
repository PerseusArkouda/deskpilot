from __future__ import annotations

import asyncio
import base64
import logging
import os
from typing import Any

from deskpilot_core.config import DeskPilotConfig, VoiceConfig
from deskpilot_core.models import VoiceState
from deskpilot_voice.audio import AudioInputStream, AudioOutputStream, pcm16_rms
from deskpilot_voice.backends.base import VoiceCallbacks
from deskpilot_voice.tools import DEFAULT_VOICE_SYSTEM_PROMPT, DeskPilotToolRegistry

logger = logging.getLogger("deskpilot.voice.gemini_live")


def build_live_connect_config(
    config: VoiceConfig,
    tool_registry: DeskPilotToolRegistry,
) -> Any:
    """Build Gemini 3.8 LiveConnectConfig following official Live API protocol."""
    from google.genai import types

    sys_text = (config.system_prompt or "").strip() or DEFAULT_VOICE_SYSTEM_PROMPT
    model_lower = (config.gemini_model or "gemini-3.8-live").lower()

    kwargs: dict[str, Any] = {
        "response_modalities": [types.Modality.AUDIO],
        "system_instruction": types.Content(parts=[types.Part(text=sys_text)]),
        "speech_config": types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=(config.gemini_voice or "Puck").strip() or "Puck"
                )
            )
        ),
        "input_audio_transcription": types.AudioTranscriptionConfig(),
        "output_audio_transcription": types.AudioTranscriptionConfig(),
        "tools": [types.Tool(function_declarations=tool_registry.to_gemini_function_declarations())],
    }

    # Gemini 3.8 Live rejects thinking_config on base gemini-3.8-live,
    # while gemini-3.8-live-extended-thinking uses background thinking_config.
    if "extended-thinking" in model_lower:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="low")

    return types.LiveConnectConfig(**kwargs)


async def handle_live_message(
    message: Any,
    session: Any,
    tool_registry: DeskPilotToolRegistry,
    callbacks: VoiceCallbacks,
    output_stream: AudioOutputStream,
    *,
    continuous: bool = False,
) -> None:
    """Process one Gemini Live server message (audio chunks, transcripts, barge-in, tool calls)."""
    from google.genai import types

    server_content = getattr(message, "server_content", None)
    if server_content is not None:
        if getattr(server_content, "interrupted", False) is True:
            output_stream.clear()
            callbacks.on_audio_level(0.0)
            callbacks.on_state(
                VoiceState.LISTENING if continuous else VoiceState.IDLE,
                "Interrupted",
            )

        model_turn = getattr(server_content, "model_turn", None)
        if model_turn is not None and getattr(model_turn, "parts", None):
            for part in model_turn.parts:
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    raw = inline.data
                    if isinstance(raw, str):
                        pcm = base64.b64decode(raw)
                    else:
                        pcm = bytes(raw)
                    if pcm:
                        output_stream.enqueue(pcm)
                        callbacks.on_state(VoiceState.SPEAKING, "Speaking...")
                        callbacks.on_audio_level(max(0.2, pcm16_rms(pcm)))

        in_tx = getattr(server_content, "input_transcription", None)
        if in_tx is not None and getattr(in_tx, "text", None):
            txt = str(in_tx.text).strip()
            if txt:
                callbacks.on_transcript("user", txt)

        out_tx = getattr(server_content, "output_transcription", None)
        if out_tx is not None and getattr(out_tx, "text", None):
            txt = str(out_tx.text).strip()
            if txt:
                callbacks.on_transcript("assistant", txt)

    tool_call = getattr(message, "tool_call", None)
    if tool_call is not None and getattr(tool_call, "function_calls", None):
        callbacks.on_state(VoiceState.THINKING, "Running tool...")
        responses = []
        for call in tool_call.function_calls:
            call_name = str(getattr(call, "name", "") or "")
            call_args = dict(getattr(call, "args", None) or {})
            callbacks.on_transcript("tool", f"{call_name}({call_args})")
            result = await tool_registry.execute(call_name, call_args)
            responses.append(
                types.FunctionResponse(
                    id=getattr(call, "id", None),
                    name=call_name,
                    response={"result": result},
                )
            )
        if responses:
            await session.send_tool_response(function_responses=responses)

    interaction_status = getattr(message, "interaction_status", None)
    turn_complete = getattr(server_content, "turn_complete", False) if server_content else False
    if interaction_status == "IDLE" or (turn_complete and interaction_status != "IN_PROGRESS"):
        if not output_stream.is_playing:
            callbacks.on_audio_level(0.0)
            callbacks.on_state(
                VoiceState.LISTENING if continuous else VoiceState.IDLE,
                "Listening..." if continuous else "Ready",
            )


class GeminiLiveVoiceBackend:
    """Native bidirectional Gemini 3.8 Live API voice companion (<400ms latency + barge-in)."""

    name = "gemini_live"

    def __init__(self, tool_registry: DeskPilotToolRegistry) -> None:
        self._tools = tool_registry
        self._config: DeskPilotConfig | None = None
        self._callbacks: VoiceCallbacks | None = None
        self._session: Any = None
        self._session_task: asyncio.Task[None] | None = None
        self._sender_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._audio_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=128)
        self._mic_stream: AudioInputStream | None = None
        self._speaker_stream: AudioOutputStream | None = None
        self._listening = False
        self._ready_event = asyncio.Event()
        self._stop_event = asyncio.Event()
        self._connect_error: str | None = None

    async def start(self, config: DeskPilotConfig, callbacks: VoiceCallbacks) -> None:
        self._config = config
        self._callbacks = callbacks
        self._loop = asyncio.get_running_loop()
        self._stop_event.clear()
        self._ready_event.clear()
        self._connect_error = None

        vcfg = config.voice
        api_key = (vcfg.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not api_key:
            raise RuntimeError(
                "Gemini API key is missing. Add it in Voice settings or set GEMINI_API_KEY."
            )

        self._speaker_stream = AudioOutputStream(
            device=vcfg.output_device,
            sample_rate=24000,
            on_level=lambda lvl: callbacks.on_audio_level(lvl) if self._speaker_stream and self._speaker_stream.is_playing else None,
        )
        self._speaker_stream.start()

        self._mic_stream = AudioInputStream(
            on_chunk=self._on_mic_chunk,
            device=vcfg.input_device,
            sample_rate=16000,
            blocksize=1600,
        )
        self._mic_stream.start()

        self._session_task = asyncio.create_task(
            self._run_session(api_key, config), name="deskpilot-gemini-live"
        )
        await asyncio.wait_for(self._ready_event.wait(), timeout=12.0)
        if self._connect_error:
            await self.stop()
            raise RuntimeError(self._connect_error)

        if vcfg.activation_mode == "continuous":
            self._listening = True
            callbacks.on_state(VoiceState.LISTENING, "Live listening...")
        else:
            self._listening = False
            callbacks.on_state(VoiceState.IDLE, "Live ready (PTT)")

    def _on_mic_chunk(self, chunk: bytes, level: float) -> None:
        if not self._listening or self._loop is None or self._callbacks is None:
            return
        if self._config and self._config.voice.barge_in and level > 0.28 and self._speaker_stream and self._speaker_stream.is_playing:
            self._speaker_stream.clear()
        self._callbacks.on_audio_level(level)
        if self._loop.is_running():
            def _put() -> None:
                if self._audio_queue.full():
                    try:
                        self._audio_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    self._audio_queue.put_nowait(chunk)
                except asyncio.QueueFull:
                    pass

            self._loop.call_soon_threadsafe(_put)

    async def _run_session(self, api_key: str, config: DeskPilotConfig) -> None:
        from google import genai
        from google.genai import types

        assert self._callbacks is not None
        assert self._speaker_stream is not None
        vcfg = config.voice
        client = genai.Client(api_key=api_key)
        live_cfg = build_live_connect_config(vcfg, self._tools)
        continuous = vcfg.activation_mode == "continuous"

        try:
            async with client.aio.live.connect(
                model=(vcfg.gemini_model or "gemini-3.8-live").strip(),
                config=live_cfg,
            ) as session:
                self._session = session
                self._ready_event.set()

                async def _send_audio() -> None:
                    while not self._stop_event.is_set():
                        chunk = await self._audio_queue.get()
                        if self._stop_event.is_set():
                            break
                        await session.send_realtime_input(
                            audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                        )

                self._sender_task = asyncio.create_task(_send_audio(), name="deskpilot-gemini-send")
                async for message in session.receive():
                    if self._stop_event.is_set():
                        break
                    await handle_live_message(
                        message,
                        session,
                        self._tools,
                        self._callbacks,
                        self._speaker_stream,
                        continuous=continuous,
                    )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self._connect_error = f"Gemini Live connection failed: {exc}"
            self._ready_event.set()
            self._callbacks.on_error(self._connect_error)
            self._callbacks.on_state(VoiceState.ERROR, "Live error")
        finally:
            self._session = None
            if self._sender_task and not self._sender_task.done():
                self._sender_task.cancel()
            self._ready_event.set()

    async def stop(self) -> None:
        self._listening = False
        self._stop_event.set()
        if self._mic_stream:
            self._mic_stream.stop()
            self._mic_stream = None
        if self._speaker_stream:
            self._speaker_stream.stop()
            self._speaker_stream = None
        if self._sender_task and not self._sender_task.done():
            self._sender_task.cancel()
        if self._session_task and not self._session_task.done():
            self._session_task.cancel()
            try:
                await asyncio.wait_for(self._session_task, timeout=2.0)
            except Exception:
                pass
        self._session_task = None
        self._sender_task = None
        self._session = None

    async def start_listening(self) -> None:
        if self._speaker_stream and self._speaker_stream.is_playing:
            await self.interrupt()
        self._listening = True
        if self._callbacks:
            self._callbacks.on_state(VoiceState.LISTENING, "Listening...")

    async def stop_listening(self) -> None:
        self._listening = False
        if self._callbacks:
            self._callbacks.on_audio_level(0.0)
            self._callbacks.on_state(VoiceState.THINKING, "Thinking...")
        if self._session is not None:
            try:
                await self._session.send_realtime_input(audio_stream_end=True)
            except Exception as exc:
                logger.debug("audio_stream_end failed: %s", exc)

    async def send_text(self, text: str) -> None:
        if not text.strip():
            return
        if self._session is None:
            raise RuntimeError("Gemini Live session is not connected.")
        if self._callbacks:
            self._callbacks.on_transcript("user", text.strip())
            self._callbacks.on_state(VoiceState.THINKING, "Thinking...")
        await self._session.send_realtime_input(text=text.strip())

    async def interrupt(self) -> None:
        if self._speaker_stream:
            self._speaker_stream.clear()
        if self._callbacks:
            self._callbacks.on_audio_level(0.0)
            continuous = bool(self._config and self._config.voice.activation_mode == "continuous")
            self._callbacks.on_state(
                VoiceState.LISTENING if (continuous or self._listening) else VoiceState.IDLE,
                "Interrupted",
            )
