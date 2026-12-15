from __future__ import annotations

import collections
import io
import logging
import os
import threading
from typing import Any, Callable
import wave

import numpy as np

logger = logging.getLogger("deskpilot.voice.audio")


def _import_sounddevice():
    if os.environ.get("DESKPILOT_HEADLESS") == "1":
        return None
    try:
        import sounddevice as sd

        return sd
    except Exception as exc:
        logger.debug("sounddevice unavailable: %s", exc)
        return None


def pcm16_rms(chunk: bytes) -> float:
    """Compute normalized RMS amplitude (0.0..1.0) for a PCM16 mono buffer."""
    if not chunk or len(chunk) < 2:
        return 0.0
    usable = len(chunk) - (len(chunk) % 2)
    samples = np.frombuffer(chunk[:usable], dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(samples * samples)))
    # Boost gentle mic levels perceptually while clamping cleanly at 1.0
    return max(0.0, min(1.0, rms * 4.0))


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes inside a standard RIFF WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def generate_chime_pcm16(sample_rate: int = 24000, duration_s: float = 0.22) -> bytes:
    """Generate a pleasant soft two-note chime for audio output verification."""
    n = int(sample_rate * duration_s)
    t = np.linspace(0.0, duration_s, n, endpoint=False)
    half = n // 2
    sig = np.zeros(n, dtype=np.float32)
    sig[:half] = 0.25 * np.sin(2.0 * np.pi * 587.33 * t[:half])
    sig[half:] = 0.28 * np.sin(2.0 * np.pi * 880.0 * t[half:])
    env = np.minimum(1.0, np.linspace(0.0, 12.0, n)) * np.linspace(1.0, 0.08, n)
    pcm = np.clip(sig * env * 32767.0, -32768, 32767).astype(np.int16)
    return pcm.tobytes()


class AudioIO:
    """Cross-platform PortAudio device discovery & stream factory (graceful when headless)."""

    @staticmethod
    def is_available() -> bool:
        return _import_sounddevice() is not None

    @staticmethod
    def list_devices() -> dict[str, list[dict[str, Any]]]:
        sd = _import_sounddevice()
        if sd is None:
            return {"inputs": [], "outputs": []}
        try:
            devices = sd.query_devices()
            default_in, default_out = sd.default.device
        except Exception as exc:
            logger.debug("Audio device enumeration failed: %s", exc)
            return {"inputs": [], "outputs": []}

        inputs: list[dict[str, Any]] = []
        outputs: list[dict[str, Any]] = []
        for idx, dev in enumerate(devices):
            name = str(dev.get("name", f"Device {idx}"))
            if int(dev.get("max_input_channels", 0)) > 0:
                inputs.append({"id": idx, "name": name, "is_default": idx == default_in})
            if int(dev.get("max_output_channels", 0)) > 0:
                outputs.append({"id": idx, "name": name, "is_default": idx == default_out})
        return {"inputs": inputs, "outputs": outputs}

    @staticmethod
    def resolve_device(spec: str, kind: str) -> int | str | None:
        cleaned = (spec or "default").strip()
        if not cleaned or cleaned.lower() == "default":
            return None
        try:
            return int(cleaned)
        except ValueError:
            pass
        listing = AudioIO.list_devices()
        pool = listing["inputs"] if kind == "input" else listing["outputs"]
        lowered = cleaned.lower()
        for dev in pool:
            if lowered in str(dev["name"]).lower():
                return int(dev["id"])
        return None


class AudioInputStream:
    """Streams 16kHz mono PCM16 frames from the selected microphone."""

    def __init__(
        self,
        on_chunk: Callable[[bytes, float], None],
        device: str = "default",
        sample_rate: int = 16000,
        blocksize: int = 1600,
    ) -> None:
        self._on_chunk = on_chunk
        self._device = device
        self._sample_rate = sample_rate
        self._blocksize = blocksize
        self._stream: Any = None
        self._running = False

    def start(self) -> bool:
        if self._running:
            return True
        sd = _import_sounddevice()
        if sd is None:
            return False
        dev = AudioIO.resolve_device(self._device, "input")

        def _callback(indata: Any, frames: int, _time_info: Any, _status: Any) -> None:
            if not self._running or frames <= 0:
                return
            chunk = bytes(indata)
            self._on_chunk(chunk, pcm16_rms(chunk))

        try:
            self._stream = sd.RawInputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="int16",
                blocksize=self._blocksize,
                device=dev,
                callback=_callback,
            )
            self._running = True
            self._stream.start()
            return True
        except Exception as exc:
            self._running = False
            self._stream = None
            logger.warning("Failed to open microphone input stream: %s", exc)
            return False

    def stop(self) -> None:
        self._running = False
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass


class AudioOutputStream:
    """Thread-safe jitter-free PCM16 playback stream with instant barge-in queue clear."""

    def __init__(
        self,
        device: str = "default",
        sample_rate: int = 24000,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        self._device = device
        self._sample_rate = sample_rate
        self._on_level = on_level
        self._lock = threading.Lock()
        self._chunks: collections.deque[bytes] = collections.deque()
        self._offset = 0
        self._stream: Any = None
        self._running = False
        self._playing = False

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._playing or bool(self._chunks)

    def start(self) -> bool:
        if self._running:
            return True
        sd = _import_sounddevice()
        if sd is None:
            return False
        dev = AudioIO.resolve_device(self._device, "output")

        def _callback(outdata: bytearray, frames: int, _time_info: Any, _status: Any) -> None:
            out_len = len(outdata)
            if not self._running:
                outdata[:] = b"\x00" * out_len
                return
            needed = min(out_len, frames * 2)  # mono int16 = 2 bytes/frame
            filled = 0
            buf = bytearray(out_len)
            with self._lock:
                while filled < needed and self._chunks:
                    head = self._chunks[0]
                    avail = len(head) - self._offset
                    take = min(needed - filled, avail)
                    buf[filled : filled + take] = head[self._offset : self._offset + take]
                    filled += take
                    self._offset += take
                    if self._offset >= len(head):
                        self._chunks.popleft()
                        self._offset = 0
                self._playing = filled > 0
            outdata[:] = bytes(buf)
            if self._on_level is not None and self._running:
                lvl = pcm16_rms(bytes(buf[:filled])) if filled > 0 else 0.0
                try:
                    self._on_level(lvl)
                except Exception:
                    pass

        try:
            self._stream = sd.RawOutputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="int16",
                blocksize=1200,
                device=dev,
                callback=_callback,
            )
            self._running = True
            self._stream.start()
            return True
        except Exception as exc:
            self._running = False
            self._stream = None
            logger.warning("Failed to open speaker output stream: %s", exc)
            return False

    def enqueue(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        if not self._running:
            self.start()
        with self._lock:
            self._chunks.append(pcm_bytes)
            self._playing = True

    def clear(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._offset = 0
            self._playing = False
        if self._on_level is not None:
            try:
                self._on_level(0.0)
            except Exception:
                pass

    def stop(self) -> None:
        self.clear()
        self._running = False
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
