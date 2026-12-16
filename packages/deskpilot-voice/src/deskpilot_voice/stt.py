from __future__ import annotations
import os
import sys
_GLOBAL_WHISPER_CACHE: dict[str, object] = {}

import asyncio
import importlib.util
import io
import logging
from typing import Any

import httpx

from deskpilot_core.config import VoiceConfig
from deskpilot_voice.audio import pcm16_to_wav_bytes

logger = logging.getLogger("deskpilot.voice.stt")


class STTService:
    """Pluggable Speech-to-Text supporting local faster-whisper and OpenAI-compatible HTTP endpoints."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._whisper_cache: dict[str, Any] = {}
        self._worker_proc = None

    @staticmethod
    def faster_whisper_installed() -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def detect_capabilities(self, config: VoiceConfig) -> dict[str, Any]:
        fw = self.faster_whisper_installed()
        endpoint = (config.stt_endpoint or "").strip()
        return {
            "faster_whisper_installed": fw,
            "openai_endpoint_configured": bool(endpoint),
            "ready": fw or bool(endpoint),
            "engines": [
                *(["faster_whisper"] if fw else []),
                *(["openai_compatible"] if endpoint else []),
            ],
        }

    def _get_whisper_model(self, model_name: str):
        if model_name in self._whisper_cache:
            return self._whisper_cache[model_name]
        from faster_whisper import WhisperModel

        model = WhisperModel(model_name or "small", device="cpu", compute_type="int8", cpu_threads=2)
        self._whisper_cache[model_name] = model
        return model

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        config: VoiceConfig,
        sample_rate: int = 16000,
    ) -> str:
        if not pcm_bytes or len(pcm_bytes) < 640:
            return ""
        wav_bytes = pcm16_to_wav_bytes(pcm_bytes, sample_rate=sample_rate)

        engine = config.stt_engine
        if engine == "faster_whisper" or (engine == "auto" and self.faster_whisper_installed()):
            if not self.faster_whisper_installed():
                raise RuntimeError(
                    "faster-whisper is not installed. Run `pip install faster-whisper` "
                    "or configure an OpenAI-compatible STT endpoint."
                )
            return await self._transcribe_faster_whisper(wav_bytes, config)

        if engine == "openai_compatible" or (config.stt_endpoint or "").strip():
            return await self._transcribe_openai_http(wav_bytes, config)

        raise RuntimeError(
            "No Speech-to-Text engine available for Subscription CLI / Local LLM mode. "
            "Install `pip install faster-whisper` for local STT, set an OpenAI-compatible STT endpoint, "
            "or use Gemini Live which processes audio natively."
        )

    async def _transcribe_faster_whisper(self, wav_bytes: bytes, config: VoiceConfig) -> str:
        import asyncio
        import json
        import tempfile
        from pathlib import Path

        worker_script = Path(__file__).with_name("_whisper_worker.py")
        if self._worker_proc is None or self._worker_proc.returncode is not None:
            self._worker_proc = await asyncio.create_subprocess_exec(
                sys.executable,
                str(worker_script),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(wav_bytes)
            wav_path = tmp.name

        try:
            lang = getattr(config, "stt_language", None) or getattr(config, "language", None) or ""
            payload = json.dumps({
                "wav_path": wav_path,
                "model": config.stt_model or "small",
                "language": lang,
            }) + "\n"
            assert self._worker_proc.stdin and self._worker_proc.stdout
            self._worker_proc.stdin.write(payload.encode("utf-8"))
            await self._worker_proc.stdin.drain()
            raw = await asyncio.wait_for(self._worker_proc.stdout.readline(), timeout=120.0)
            if not raw:
                self._worker_proc = None
                raise RuntimeError("Whisper worker process exited unexpectedly.")
            resp = json.loads(raw.decode("utf-8"))
            if resp.get("error"):
                raise RuntimeError(resp["error"])
            return str(resp.get("text") or "").strip()
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass

    async def _transcribe_openai_http(self, wav_bytes: bytes, config: VoiceConfig) -> str:
        endpoint = (config.stt_endpoint or "").strip().rstrip("/")
        if not endpoint:
            raise RuntimeError("STT endpoint URL is empty.")
        url = endpoint if endpoint.endswith("/audio/transcriptions") else f"{endpoint}/audio/transcriptions"
        headers: dict[str, str] = {}
        if config.stt_api_key:
            headers["Authorization"] = f"Bearer {config.stt_api_key}"
        data: dict[str, str] = {"model": config.stt_model or "whisper-1"}
        if config.stt_language and config.stt_language != "auto":
            data["language"] = config.stt_language
        files = {"file": ("speech.wav", wav_bytes, "audio/wav")}
        async with httpx.AsyncClient(timeout=30.0, transport=self._transport) as client:
            resp = await client.post(url, data=data, files=files, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            return str(payload.get("text", "")).strip()
