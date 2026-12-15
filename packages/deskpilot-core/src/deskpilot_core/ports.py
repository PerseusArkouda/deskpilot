from __future__ import annotations

from typing import Any, Callable, Protocol, runtime_checkable

from deskpilot_core.config import CompanionConfig, VLMConfig
from deskpilot_core.models import (
    ActionType,
    AuditEntry,
    BBox,
    CompanionMood,
    GhostCursorEvent,
    KeycapEvent,
    OverlayAnnotation,
    PlatformCapabilities,
    SafetyMode,
    ScreenDiff,
    UIElement,
    VLMTestResult,
    WindowActionType,
    WindowContext,
    WindowInfo,
)


@runtime_checkable
class AccessibilityProvider(Protocol):
    """Extracts foreground window context and native OS accessibility controls."""

    async def get_active_window_context(self) -> WindowContext: ...

    async def get_active_window_tree(
        self, max_elements: int = 80, max_depth: int = 8, timeout_ms: int = 650
    ) -> tuple[WindowContext, list[UIElement]]: ...


@runtime_checkable
class ScreenCaptureProvider(Protocol):
    """Captures screen/region frames and computes fast in-memory frame diffs."""

    async def compute_diff(self) -> ScreenDiff: ...

    async def capture_base64(
        self,
        bbox: BBox | None = None,
        max_dim: int | None = 1280,
        fmt: str = "JPEG",
    ) -> tuple[str, int, int, int, int, float, float]:
        """Return (b64_data, img_w, img_h, origin_x, origin_y, scale_x, scale_y)."""
        ...

    async def capture_rgba(
        self,
        bbox: BBox | None = None,
        max_dim: int | None = 1600,
    ) -> tuple[bytes, int, int, int, int, float, float]:
        """Return (rgba_bytes, img_w, img_h, origin_x, origin_y, scale_x, scale_y)."""
        ...

    async def compute_region_diff(self, bbox: BBox, reference_bytes: bytes | None = None) -> tuple[float, bytes]:
        """Compare a screen region against previous bytes; return (diff_ratio, current_bytes)."""
        ...


@runtime_checkable
class InputExecutor(Protocol):
    """Injects OS mouse and keyboard events."""

    async def execute(
        self,
        action: ActionType,
        x: int | None = None,
        y: int | None = None,
        to_x: int | None = None,
        to_y: int | None = None,
        text: str | None = None,
        keys: list[str] | None = None,
        delta_y: int = 0,
    ) -> None: ...


@runtime_checkable
class WindowManager(Protocol):
    """Native OS window management, application launching, and clipboard interface."""

    async def list_windows(self) -> list[WindowInfo]: ...

    async def control_window(
        self, action: WindowActionType, target: str | None = None
    ) -> tuple[bool, str, WindowInfo | None]: ...

    async def launch_or_open(self, target: str, kind: str = "auto") -> tuple[bool, str]: ...

    async def read_clipboard(self) -> str: ...

    async def write_clipboard(self, text: str) -> None: ...


@runtime_checkable
class OverlayRenderer(Protocol):
    """Renders non-intrusive click-through screen overlays and the ambient companion widget."""

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def show_annotation(self, annotation: OverlayAnnotation) -> None: ...

    def show_annotations(self, annotations: list[OverlayAnnotation]) -> None: ...

    def clear_annotations(self, annotation_id: str | None = None) -> None: ...

    def show_cursor_action(self, event: GhostCursorEvent) -> None: ...

    def show_keycap(self, event: KeycapEvent) -> None: ...

    def set_companion_config(self, config: CompanionConfig) -> None: ...

    def set_companion_state(
        self,
        mood: CompanionMood,
        status_text: str = "",
        safety_mode: SafetyMode = SafetyMode.GUIDE,
        killed: bool = False,
        audio_level: float = 0.0,
    ) -> None: ...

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
    ) -> None: ...


@runtime_checkable
class KillSwitchMonitor(Protocol):
    """Global emergency hotkey and user-mouse-override detector."""

    def start(self, on_trigger: Callable[[str], Any]) -> None: ...

    def stop(self) -> None: ...

    def update_thresholds(self, double_esc_window_ms: int, mouse_override_px: int) -> None: ...

    def begin_action_guard(self, expected_x: int | None, expected_y: int | None) -> None: ...

    def end_action_guard(self) -> None: ...


@runtime_checkable
class VLMProvider(Protocol):
    """Runtime-agnostic Vision-Language Model client."""

    async def list_models(self, config: VLMConfig) -> list[str]: ...

    async def test_connection(self, config: VLMConfig) -> VLMTestResult: ...

    async def ground_elements(
        self,
        config: VLMConfig,
        image_b64: str,
        img_w: int,
        img_h: int,
        origin_x: int,
        origin_y: int,
        scale_x: float,
        scale_y: float,
        query: str | None = None,
    ) -> list[UIElement]: ...

    async def describe_region(
        self,
        config: VLMConfig,
        image_b64: str,
        prompt: str,
    ) -> str: ...


@runtime_checkable
class AuditSink(Protocol):
    """Persistent or in-memory audit trail storage."""

    async def record(self, entry: AuditEntry) -> None: ...

    async def query(
        self,
        limit: int = 100,
        offset: int = 0,
        category: str | None = None,
        status: str | None = None,
    ) -> list[AuditEntry]: ...

    async def clear(self) -> None: ...


@runtime_checkable
class OCRProvider(Protocol):
    """Fast local text & paragraph block extractor (Tier 1.5 perception)."""

    @property
    def engine_name(self) -> str: ...

    @property
    def available(self) -> bool: ...

    def available_languages(self) -> list[str]: ...

    async def extract_elements(
        self,
        rgba_bytes: bytes,
        width: int,
        height: int,
        origin_x: int = 0,
        origin_y: int = 0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        language: str = "auto",
    ) -> list[UIElement]: ...


@runtime_checkable
class PlatformAdapter(Protocol):
    """Composite adapter bundling all OS-specific implementations."""

    name: str
    accessibility: AccessibilityProvider
    ocr: OCRProvider
    capture: ScreenCaptureProvider
    input: InputExecutor
    windows: WindowManager
    overlay: OverlayRenderer
    kill_switch: KillSwitchMonitor

    def capabilities(self) -> PlatformCapabilities: ...

    async def startup(self) -> None: ...

    async def shutdown(self) -> None: ...
