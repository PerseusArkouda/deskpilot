from __future__ import annotations

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import PlatformCapabilities
from deskpilot_platform.common.capture import MssScreenCapture
from deskpilot_platform.common.killswitch import GlobalKillSwitchMonitor
from deskpilot_platform.common.ocr import NoopOCRProvider, TesseractOCRProvider
from deskpilot_platform.common.overlay import NoopOverlayService
from deskpilot_platform.common.overlay_factory import create_overlay_service
from deskpilot_platform.linux.accessibility import LinuxATSPIAccessibilityProvider
from deskpilot_platform.linux.input import LinuxInputExecutor
from deskpilot_platform.linux.window_manager import LinuxWindowManager


class LinuxPlatformAdapter:
    """Linux platform adapter using AT-SPI2, mss, pynput, and Tk overlay."""

    name = "linux"

    def __init__(
        self,
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
        headless: bool = False,
    ) -> None:
        self.accessibility = LinuxATSPIAccessibilityProvider()
        tess = TesseractOCRProvider()
        self.ocr = tess if tess.available else NoopOCRProvider()
        self.capture = MssScreenCapture()
        self.input = LinuxInputExecutor()
        self.windows = LinuxWindowManager()
        self.overlay = create_overlay_service(
            enable_overlay=enable_overlay,
            companion_config=companion_config,
            headless=headless,
        )
        self.kill_switch = GlobalKillSwitchMonitor()

    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            platform_name="linux",
            os_display="Linux (AT-SPI2 + X11/pynput)",
            accessibility=True,
            ocr=self.ocr.available,
            screen_capture=True,
            input_injection=True,
            overlay=not isinstance(self.overlay, NoopOverlayService),
            companion_widget=not isinstance(self.overlay, NoopOverlayService),
            kill_switch=True,
            notes="Best supported under X11 or XWayland with python3-pyatspi.",
        )

    async def startup(self) -> None:
        self.overlay.start()

    async def shutdown(self) -> None:
        self.kill_switch.stop()
        self.overlay.stop()
