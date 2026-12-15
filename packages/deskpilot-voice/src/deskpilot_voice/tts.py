from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Callable

import httpx

from deskpilot_core.config import VoiceConfig
from deskpilot_voice.audio import AudioOutputStream, pcm16_rms

logger = logging.getLogger("deskpilot.voice.tts")

NEURAL_VOICES: list[dict[str, str]] = [
    {"id": "en-US-AvaMultilingualNeural", "label": "Ava (Multilingual · English / Greek / 90+ langs)"},
    {"id": "en-US-AndrewMultilingualNeural", "label": "Andrew (Multilingual Male)"},
    {"id": "el-GR-AthinaNeural", "label": "Athina (Ελληνικά Native Female)"},
    {"id": "el-GR-NestorasNeural", "label": "Nestoras (Ελληνικά Native Male)"},
    {"id": "en-US-EmmaMultilingualNeural", "label": "Emma (Multilingual Female)"},
    {"id": "en-US-BrianMultilingualNeural", "label": "Brian (Multilingual Male)"},
]


def _clean_for_speech(text: str) -> str:
    cleaned = re.sub(r"```[\s\S]*?```", " ", text)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"[*_#>]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:1600]


class TTSService:
    """Cross-platform Text-to-Speech supporting OS native voices and OpenAI-compatible HTTP TTS."""

    def __init__(
        self,
        output_stream: AudioOutputStream | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._output = output_stream or AudioOutputStream()
        self._transport = transport
        self._proc: asyncio.subprocess.Process | None = None
        self._active_output: AudioOutputStream | None = None
        self._stop_requested = False

    @staticmethod
    def edge_neural_available() -> bool:
        return (
            importlib.util.find_spec("edge_tts") is not None
            and importlib.util.find_spec("miniaudio") is not None
        )

    @staticmethod
    def detect_capabilities(config: VoiceConfig) -> dict[str, Any]:
        if sys.platform == "win32":
            os_native = shutil.which("powershell") is not None
            native_label = "Windows System.Speech"
        elif sys.platform == "darwin":
            os_native = shutil.which("say") is not None
            native_label = "macOS say"
        else:
            os_native = any(shutil.which(cmd) for cmd in ("espeak-ng", "spd-say", "espeak"))
            native_label = "espeak-ng / speech-dispatcher"

        edge_ok = TTSService.edge_neural_available()
        endpoint = (config.tts_endpoint or "").strip()
        return {
            "edge_neural_available": edge_ok,
            "neural_voices": list(NEURAL_VOICES),
            "os_native_available": os_native,
            "os_native_engine": native_label,
            "openai_endpoint_configured": bool(endpoint),
            "ready": edge_ok or os_native or bool(endpoint),
        }

    async def speak(
        self,
        text: str,
        config: VoiceConfig,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        spoken = _clean_for_speech(text)
        if not spoken or config.tts_engine == "none":
            return
        if os.environ.get("DESKPILOT_HEADLESS") == "1":
            return

        self._stop_requested = False
        engine = config.tts_engine
        if engine == "openai_compatible" or (engine == "auto" and (config.tts_endpoint or "").strip()):
            try:
                await self._speak_openai_http(spoken, config, on_level=on_level)
                return
            except Exception as exc:
                logger.warning("OpenAI-compatible TTS failed (%s); falling back", exc)

        if engine == "edge_neural" or (engine == "auto" and self.edge_neural_available()):
            try:
                await self._speak_edge_neural(spoken, config, on_level=on_level)
                return
            except Exception as exc:
                logger.warning("Edge Neural TTS failed (%s); falling back to OS TTS", exc)

        await self._speak_os_native(spoken, config, on_level=on_level)

    async def stop(self) -> None:
        self._stop_requested = True
        self._output.clear()
        active = self._active_output
        self._active_output = None
        if active is not None:
            active.stop()
        proc = self._proc
        self._proc = None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def _speak_edge_neural(
        self,
        text: str,
        config: VoiceConfig,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        import edge_tts
        import miniaudio

        voice = (config.tts_voice or "").strip() or "en-US-AvaMultilingualNeural"
        mp3_buf = bytearray()
        communicate = edge_tts.Communicate(text, voice)
        async for chunk in communicate.stream():
            if self._stop_requested:
                return
            if chunk.get("type") == "audio" and chunk.get("data"):
                mp3_buf.extend(chunk["data"])

        if not mp3_buf or self._stop_requested:
            return

        def _decode() -> bytes:
            decoded = miniaudio.decode(
                bytes(mp3_buf),
                output_format=miniaudio.SampleFormat.SIGNED16,
                nchannels=1,
                sample_rate=24000,
            )
            return bytes(decoded.samples)

        pcm = await asyncio.to_thread(_decode)
        if not pcm or self._stop_requested:
            return

        out = AudioOutputStream(
            device=config.output_device,
            sample_rate=24000,
            on_level=on_level,
        )
        self._active_output = out
        try:
            if not out.start():
                raise RuntimeError("AudioOutputStream unavailable for Edge Neural TTS")
            out.enqueue(pcm)
            while out.is_playing and not self._stop_requested:
                await asyncio.sleep(0.06)
        finally:
            if self._active_output is out:
                self._active_output = None
            out.stop()
            if on_level:
                on_level(0.0)

    async def _speak_openai_http(
        self,
        text: str,
        config: VoiceConfig,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        endpoint = (config.tts_endpoint or "").strip().rstrip("/")
        if not endpoint:
            raise RuntimeError("TTS endpoint URL is empty.")
        url = endpoint if endpoint.endswith("/audio/speech") else f"{endpoint}/audio/speech"
        headers = {"Content-Type": "application/json"}
        if config.tts_api_key:
            headers["Authorization"] = f"Bearer {config.tts_api_key}"
        payload = {
            "model": "tts-1",
            "input": text,
            "voice": config.tts_voice or "alloy",
            "response_format": "pcm",
        }
        async with httpx.AsyncClient(timeout=30.0, transport=self._transport) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            pcm = resp.content

        if not pcm or self._stop_requested:
            return
        self._output.enqueue(pcm)
        if on_level:
            on_level(max(0.25, pcm16_rms(pcm)))
        while self._output.is_playing and not self._stop_requested:
            await asyncio.sleep(0.08)
        if on_level:
            on_level(0.0)

    async def _speak_os_native(
        self,
        text: str,
        config: VoiceConfig,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        cmd: list[str]
        stdin_bytes: bytes | None = None
        env = dict(os.environ)

        if sys.platform == "win32":
            ps = shutil.which("powershell") or "powershell.exe"
            voice_sel = ""
            if config.tts_voice:
                env["DESKPILOT_TTS_VOICE"] = config.tts_voice
                voice_sel = "try { $s.SelectVoice($env:DESKPILOT_TTS_VOICE) } catch {}; "
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                + voice_sel
                + "$t = [Console]::In.ReadToEnd(); "
                "if ($t) { $s.Speak($t) }"
            )
            cmd = [ps, "-NoProfile", "-NonInteractive", "-Command", script]
            stdin_bytes = text.encode("utf-8")
        elif sys.platform == "darwin":
            cmd = ["say"]
            if config.tts_voice:
                cmd.extend(["-v", config.tts_voice])
            cmd.append(text)
        else:
            binary = shutil.which("espeak-ng") or shutil.which("spd-say") or shutil.which("espeak")
            if not binary:
                logger.debug("No Linux TTS binary found (install espeak-ng or speech-dispatcher)")
                return
            cmd = [binary]
            if config.tts_voice and "spd-say" not in binary:
                cmd.extend(["-v", config.tts_voice])
            cmd.append(text)

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=env,
                creationflags=creationflags,
            )
            self._proc = proc
            if on_level:
                on_level(0.45)
            await proc.communicate(input=stdin_bytes)
        except asyncio.CancelledError:
            await self.stop()
            raise
        except Exception as exc:
            logger.debug("OS native TTS failed: %s", exc)
        finally:
            self._proc = None
            if on_level:
                on_level(0.0)
