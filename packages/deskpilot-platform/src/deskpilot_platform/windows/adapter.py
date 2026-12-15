from __future__ import annotations

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import PlatformCapabilities
from deskpilot_platform.common.capture import MssScreenCapture
from deskpilot_platform.common.killswitch import GlobalKillSwitchMonitor
from deskpilot_platform.common.overlay import NoopOverlayService
from deskpilot_platform.common.overlay_factory import create_overlay_service
from deskpilot_platform.windows.accessibility import WinUIAAccessibilityProvider
from deskpilot_platform.windows.dpi import enable_dpi_awareness
from deskpilot_platform.windows.input import Win32InputExecutor
from deskpilot_platform.windows.ocr import create_windows_ocr_provider
from deskpilot_platform.windows.window_manager import Win32WindowManager


class WindowsPlatformAdapter:
    """Native Windows platform adapter using UIA (STA COM), mss, Win32 SendInput, and Tk overlay."""

    name = "windows"

    def __init__(
        self,
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
        headless: bool = False,
    ) -> None:
        self._dpi_aware = enable_dpi_awareness()
        self.accessibility = WinUIAAccessibilityProvider()
        self.ocr = create_windows_ocr_provider()
        self.capture = MssScreenCapture()
        self.input = Win32InputExecutor()
        self.windows = Win32WindowManager()
        self.overlay = create_overlay_service(
            enable_overlay=enable_overlay,
            companion_config=companion_config,
            headless=headless,
        )
        self.kill_switch = GlobalKillSwitchMonitor()

    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            platform_name="windows",
            os_display="Windows (UI Automation + Win32 SendInput)",
            accessibility=True,
            ocr=self.ocr.available,
            screen_capture=True,
            input_injection=True,
            overlay=not isinstance(self.overlay, NoopOverlayService),
            companion_widget=not isinstance(self.overlay, NoopOverlayService),
            kill_switch=True,
            notes=f"Per-Monitor DPI v2 aware: {self._dpi_aware}",
        )

    async def startup(self) -> None:
        self.overlay.start()

    async def shutdown(self) -> None:
        self.kill_switch.stop()
        self.overlay.stop()
        self.accessibility.close()
