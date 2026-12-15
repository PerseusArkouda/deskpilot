from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable

from deskpilot_core.config import DeskPilotConfig
from deskpilot_core.models import VoiceState


@dataclass
class VoiceCallbacks:
    """Async/thread-safe callbacks emitted by VoiceBackend implementations to VoiceManager."""

    on_state: Callable[[VoiceState, str], None]
    on_transcript: Callable[[str, str], None]
    on_audio_level: Callable[[float], None]
    on_error: Callable[[str], None]


@runtime_checkable
class VoiceBackend(Protocol):
    """Pluggable voice intelligence & speech orchestration backend."""

    name: str

    async def start(self, config: DeskPilotConfig, callbacks: VoiceCallbacks) -> None: ...

    async def stop(self) -> None: ...

    async def start_listening(self) -> None: ...

    async def stop_listening(self) -> None: ...

    async def send_text(self, text: str) -> None: ...

    async def interrupt(self) -> None: ...
