from __future__ import annotations

import asyncio
import base64
import logging
import os
import time
from typing import Any

from deskpilot_core.config import DeskPilotConfig, VoiceConfig
from deskpilot_core.models import VoiceState
from deskpilot_voice.audio import AudioInputStream, AudioOutputStream, pcm16_rms
from deskpilot_voice.backends.base import VoiceCallbacks
from deskpilot_voice.tools import DEFAULT_VOICE_SYSTEM_PROMPT, DeskPilotToolRegistry

logger = logging.getLogger("deskpilot.voice.gemini_live")
_active_delegated_tasks = 0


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
        "tools": [
            types.Tool(
                function_declarations=[
                    *[
                        d for d in tool_registry.to_gemini_function_declarations()
                        if getattr(d, "name", "") in {
                            "describe_screen",
                            "get_screen_state",
                            "list_windows",
                            "inspect_region",
                            "get_safety_status",
                        }
                    ],
                    types.FunctionDeclaration(
                        name="delegate_desktop_task",
                        description=(
                            "Delegate any action-oriented or multi-step desktop/browser task "
                            "(clicking, typing, opening apps, navigating, editing) to the background "
                            "execution agent (Codex/Claude CLI). For quick read-only questions about "
                            "what is currently on screen or which windows are open, use the direct "
                            "read-only tools (describe_screen, get_screen_state, list_windows) instead."
                        ),
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "instruction": types.Schema(
                                    type=types.Type.STRING,
                                    description="Clear, complete instruction of what to do on the user's computer.",
                                )
                            },
                            required=["instruction"],
                        ),
                    ),
                ]
            )
        ] if getattr(config, "brain_delegation", "direct") == "subscription_cli" else [types.Tool(function_declarations=tool_registry.to_gemini_function_declarations())],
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
    vcfg: Any = None,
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
            if call_name == "delegate_desktop_task" and vcfg is not None:
                call_id = getattr(call, "id", None)
                instr = str(call_args.get("instruction", "")).strip()

                global _active_delegated_tasks
                _active_delegated_tasks += 1
                callbacks.on_state(VoiceState.THINKING, f"Working ({vcfg.cli_provider})...")

                async def _run_delegated(
                    _call_id: Any = call_id,
                    _call_name: str = call_name,
                    _instr: str = instr,
                ) -> None:
                    global _active_delegated_tasks
                    import tempfile, time
                    from deskpilot_voice.backends.cli_bridge import build_cli_command, record_codex_usage
                    argv = build_cli_command(vcfg, _instr)
                    needs_stdin = vcfg.cli_provider == "codex" or (argv and argv[-1] == "-")
                    codex_prompt = (
                        "RULES: Exclusively use the deskpilot MCP tools for all screen perception "
                        "and desktop/browser actions. NEVER use built-in shell, PowerShell, cmd, "
                        "or browser tools. Be fast and reply in 1-2 concise sentences.\n\n"
                        + (
                            f"USER SAFETY RULES: {str(tool_registry._service.safety.snapshot().get('custom_safety_rules', '')).strip()}\n"
                            if getattr(tool_registry, "_service", None) and str(tool_registry._service.safety.snapshot().get('custom_safety_rules', '')).strip()
                            else ""
                        )
                        + f"TASK: {_instr}\n"
                    )
                    stdin_bytes = codex_prompt.encode("utf-8") if needs_stdin else None
                    timeout_s = max(90.0, float(vcfg.cli_timeout_s or 90.0))
                    t0 = time.monotonic()
                    logger.info("delegate_desktop_task started (%s): %s", vcfg.cli_provider, _instr[:120])
                    try:
                        proc = await asyncio.create_subprocess_exec(
                            *argv,
                            cwd=tempfile.gettempdir(),
                            stdin=asyncio.subprocess.PIPE if needs_stdin else asyncio.subprocess.DEVNULL,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                        )
                        try:
                            out_b, err_b = await asyncio.wait_for(
                                proc.communicate(input=stdin_bytes),
                                timeout=timeout_s,
                            )
                        except asyncio.TimeoutError:
                            proc.kill()
                            await proc.wait()
                            msg = f"'{vcfg.cli_provider}' CLI timed out after {int(timeout_s)}s."
                            logger.warning("delegate_desktop_task timeout: %s", msg)
                            callbacks.on_error(msg)
                            res = {"ok": False, "error": msg}
                        else:
                            out_txt = out_b.decode("utf-8", errors="replace").strip()
                            err_txt = err_b.decode("utf-8", errors="replace").strip()
                            if proc.returncode != 0:
                                detail = err_txt or out_txt or f"CLI exited with code {proc.returncode}"
                                logger.warning("delegate_desktop_task failed (rc=%s): %s", proc.returncode, detail[:200])
                                callbacks.on_error(detail)
                                res = {"ok": False, "error": detail[:2000]}
                            else:
                                elapsed = time.monotonic() - t0
                                tok = record_codex_usage(err_txt, elapsed) if vcfg.cli_provider == "codex" else 0
                                reply = out_txt or err_txt or "Done."
                                logger.info("delegate_desktop_task finished (rc=0, %.1fs, %d tokens): %s", elapsed, tok, reply[:160])
                                res = {"ok": True, "summary": reply[:2000]}
                    except Exception as exc:
                        msg = str(exc) or type(exc).__name__
                        logger.warning("delegate_desktop_task exception: %s", msg)
                        callbacks.on_error(msg)
                        res = {"ok": False, "error": msg}

                    try:
                        await session.send_tool_response(
                            function_responses=[
                                types.FunctionResponse(
                                    id=_call_id,
                                    name=_call_name,
                                    response={"result": res},
                                )
                            ]
                        )
                        logger.info("delegate_desktop_task tool response sent to Gemini Live")
                    except Exception as exc:
                        logger.warning("Failed to send delegated tool response: %s", exc)
                    finally:
                        _active_delegated_tasks = max(0, _active_delegated_tasks - 1)

                asyncio.create_task(_run_delegated(), name="deskpilot-delegate-task")
                continue
            else:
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
    if (interaction_status == "IDLE" or (turn_complete and interaction_status != "IN_PROGRESS")) and _active_delegated_tasks == 0:
        async def _reset_after_playback() -> None:
            for _ in range(300):  # up to 15s
                if not output_stream.is_playing:
                    break
                await asyncio.sleep(0.05)
            if _active_delegated_tasks > 0:
                return
            callbacks.on_audio_level(0.0)
            callbacks.on_state(
                VoiceState.LISTENING if continuous else VoiceState.IDLE,
                "Listening..." if continuous else "Ready",
            )

        if not output_stream.is_playing:
            callbacks.on_audio_level(0.0)
            callbacks.on_state(
                VoiceState.LISTENING if continuous else VoiceState.IDLE,
                "Listening..." if continuous else "Ready",
            )
        else:
            asyncio.create_task(_reset_after_playback(), name="deskpilot-reset-speaking")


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
        now = time.monotonic()
        is_speaking = bool(self._speaker_stream and self._speaker_stream.is_playing)
        if is_speaking:
            self._last_speaking_ts = now
            if self._config and self._config.voice.barge_in and level > 0.45:
                self._barge_in_hits = getattr(self, "_barge_in_hits", 0) + 1
                if self._barge_in_hits >= 3:
                    self._barge_in_hits = 0
                    self._speaker_stream.clear()
                else:
                    return
            else:
                self._barge_in_hits = 0
                return
        else:
            self._barge_in_hits = 0
            if (now - getattr(self, "_last_speaking_ts", 0.0)) < 0.45:
                return

        if self._config and self._config.voice.activation_mode == "continuous" and level < 0.015:
            chunk = bytes(len(chunk))
            level = 0.0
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

        connected_once = False
        try:
            while not self._stop_event.is_set():
                try:
                    async with client.aio.live.connect(
                        model=(vcfg.gemini_model or "gemini-3.8-live").strip(),
                        config=live_cfg,
                    ) as session:
                        self._session = session
                        connected_once = True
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
                        try:
                            while not self._stop_event.is_set():
                                async for message in session.receive():
                                    if self._stop_event.is_set():
                                        break
                                    await handle_live_message(
                                        message,
                                        session,
                                        self._tools,
                                        self._callbacks,
                                        self._speaker_stream,
                                        vcfg=vcfg, continuous=continuous,
                                    )
                        finally:
                            self._session = None
                            if self._sender_task and not self._sender_task.done():
                                self._sender_task.cancel()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not connected_once or self._stop_event.is_set():
                        self._connect_error = f"Gemini Live connection failed: {exc}"
                        self._ready_event.set()
                        self._callbacks.on_error(self._connect_error)
                        self._callbacks.on_state(VoiceState.ERROR, "Live error")
                        break
                    logger.warning("Gemini Live session dropped (%s); reconnecting...", exc)
                    await asyncio.sleep(1.5)
        except asyncio.CancelledError:
            pass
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
