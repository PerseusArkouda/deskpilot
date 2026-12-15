from __future__ import annotations

import base64
from io import BytesIO
from typing import Any, Callable

from PIL import Image, ImageDraw

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import (
    ActionType,
    BBox,
    ElementSource,
    PlatformCapabilities,
    ScreenDiff,
    UIElement,
    WindowActionType,
    WindowContext,
    WindowInfo,
)
from deskpilot_platform.common.ocr import NoopOCRProvider
from deskpilot_platform.common.overlay import NoopOverlayService


class MockAccessibilityProvider:
    """Deterministic mock accessibility provider for CI and unit tests."""

    def __init__(self) -> None:
        self.window = WindowContext(
            title="DeskPilot Demo App",
            app_name="demo.exe",
            pid=4242,
            hwnd=1001,
            bbox=BBox(x=0, y=0, width=1280, height=720),
            class_name="DemoWindowClass",
        )
        self.elements: list[UIElement] = [
            UIElement(
                id="e1",
                role="Button",
                name="Save Draft",
                bbox=BBox(x=40, y=60, width=140, height=38),
                source=ElementSource.TREE,
            ),
            UIElement(
                id="e2",
                role="Edit",
                name="Search Files",
                bbox=BBox(x=210, y=60, width=320, height=38),
                source=ElementSource.TREE,
            ),
            UIElement(
                id="e3",
                role="Button",
                name="Publish",
                bbox=BBox(x=560, y=60, width=120, height=38),
                source=ElementSource.TREE,
            ),
            UIElement(
                id="e4",
                role="CheckBox",
                name="Enable Telemetry",
                bbox=BBox(x=40, y=130, width=210, height=28),
                source=ElementSource.TREE,
            ),
        ]

    async def get_active_window_context(self) -> WindowContext:
        return self.window

    async def get_active_window_tree(
        self, max_elements: int = 80, max_depth: int = 8, timeout_ms: int = 650
    ) -> tuple[WindowContext, list[UIElement]]:
        return self.window, list(self.elements[:max_elements])


class MockScreenCaptureProvider:
    """Synthetic PIL image screen capture for headless testing."""

    def __init__(self) -> None:
        self.diff_changed = True
        self.diff_ratio = 0.05
        self.region_diff_ratio = 0.12

    def _render_test_png(self, width: int = 1280, height: int = 720) -> str:
        img = Image.new("RGB", (width, height), (15, 23, 42))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 60, 180, 98], outline=(16, 185, 129), width=2)
        draw.rectangle([210, 60, 530, 98], outline=(56, 189, 248), width=2)
        draw.rectangle([560, 60, 680, 98], outline=(245, 158, 11), width=2)
        buf = BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")

    async def compute_diff(self) -> ScreenDiff:
        return ScreenDiff(
            changed=self.diff_changed,
            diff_ratio=self.diff_ratio,
            dirty_regions=[BBox(x=40, y=60, width=140, height=38)] if self.diff_changed else [],
            compute_ms=1.2,
            screen_width=1280,
            screen_height=720,
        )

    async def capture_base64(
        self,
        bbox: BBox | None = None,
        max_dim: int | None = 1280,
        fmt: str = "JPEG",
    ) -> tuple[str, int, int, int, int, float, float]:
        w = bbox.width if bbox else 1280
        h = bbox.height if bbox else 720
        ox = bbox.x if bbox else 0
        oy = bbox.y if bbox else 0
        return self._render_test_png(w, h), w, h, ox, oy, 1.0, 1.0

    async def capture_rgba(
        self,
        bbox: BBox | None = None,
        max_dim: int | None = 1600,
    ) -> tuple[bytes, int, int, int, int, float, float]:
        w = bbox.width if bbox else 1280
        h = bbox.height if bbox else 720
        ox = bbox.x if bbox else 0
        oy = bbox.y if bbox else 0
        img = Image.new("RGBA", (w, h), (15, 23, 42, 255))
        return img.tobytes("raw", "RGBA"), w, h, ox, oy, 1.0, 1.0

    async def compute_region_diff(
        self, bbox: BBox, reference_bytes: bytes | None = None
    ) -> tuple[float, bytes]:
        if reference_bytes is None:
            return 1.0, b"before"
        return self.region_diff_ratio, b"after"


class MockInputExecutor:
    """Records all executed actions for assertions."""

    def __init__(self) -> None:
        self.executed: list[dict[str, Any]] = []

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
    ) -> None:
        self.executed.append(
            {
                "action": action,
                "x": x,
                "y": y,
                "to_x": to_x,
                "to_y": to_y,
                "text": text,
                "keys": keys,
                "delta_y": delta_y,
            }
        )


class MockWindowManager:
    """Deterministic in-memory WindowManager for tests and CI."""

    def __init__(self) -> None:
        self.windows: list[WindowInfo] = [
            WindowInfo(
                hwnd=1001,
                pid=4242,
                title="DeskPilot Demo App",
                app_name="demo.exe",
                is_active=True,
            ),
            WindowInfo(
                hwnd=1002,
                pid=4343,
                title="Mozilla Firefox",
                app_name="firefox.exe",
                is_active=False,
            ),
        ]
        self.launched: list[tuple[str, str]] = []
        self.clipboard: str = "hello from mock clipboard"

    async def list_windows(self) -> list[WindowInfo]:
        return [w.model_copy() for w in self.windows]

    async def control_window(
        self, action: WindowActionType, target: str | None = None
    ) -> tuple[bool, str, WindowInfo | None]:
        chosen: WindowInfo | None = None
        if not target:
            chosen = next((w for w in self.windows if w.is_active), self.windows[0] if self.windows else None)
        else:
            q = target.lower()
            chosen = next(
                (w for w in self.windows if q in w.app_name.lower() or q in w.title.lower()),
                None,
            )
        if chosen is None:
            return False, f"No window matching '{target}'", None

        if action == WindowActionType.MINIMIZE:
            chosen.is_minimized = True
            chosen.is_maximized = False
        elif action == WindowActionType.MAXIMIZE:
            chosen.is_maximized = True
            chosen.is_minimized = False
        elif action == WindowActionType.RESTORE:
            chosen.is_minimized = False
            chosen.is_maximized = False
        elif action == WindowActionType.FOCUS:
            for w in self.windows:
                w.is_active = (w.hwnd == chosen.hwnd)
            chosen.is_minimized = False
        elif action == WindowActionType.CLOSE:
            self.windows = [w for w in self.windows if w.hwnd != chosen.hwnd]

        return True, f"{action.value} applied to '{chosen.title}'", chosen.model_copy()

    async def launch_or_open(self, target: str, kind: str = "auto") -> tuple[bool, str]:
        self.launched.append((target, kind))
        return True, f"Mock launched '{target}'"

    async def read_clipboard(self) -> str:
        return self.clipboard

    async def write_clipboard(self, text: str) -> None:
        self.clipboard = text


class MockKillSwitchMonitor:
    def __init__(self) -> None:
        self.on_trigger: Callable[[str], Any] | None = None
        self.started = False
        self.guard_points: list[tuple[int | None, int | None]] = []

    def start(self, on_trigger: Callable[[str], Any]) -> None:
        self.on_trigger = on_trigger
        self.started = True

    def stop(self) -> None:
        self.started = False

    def update_thresholds(self, double_esc_window_ms: int, mouse_override_px: int) -> None:
        return None

    def begin_action_guard(self, expected_x: int | None, expected_y: int | None) -> None:
        self.guard_points.append((expected_x, expected_y))

    def end_action_guard(self) -> None:
        return None


class MockPlatformAdapter:
    """Headless deterministic platform adapter for testing and CI."""

    name = "mock"

    def __init__(
        self,
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
        headless: bool = True,
    ) -> None:
        self.accessibility = MockAccessibilityProvider()
        self.ocr = NoopOCRProvider()
        self.capture = MockScreenCaptureProvider()
        self.input = MockInputExecutor()
        self.windows = MockWindowManager()
        self.overlay = NoopOverlayService()
        self.kill_switch = MockKillSwitchMonitor()

    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            platform_name="mock",
            os_display="Mock Headless Platform",
            accessibility=True,
            screen_capture=True,
            input_injection=True,
            overlay=True,
            companion_widget=True,
            kill_switch=True,
            notes="Deterministic mock adapter for tests and CI.",
        )

    async def startup(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None
