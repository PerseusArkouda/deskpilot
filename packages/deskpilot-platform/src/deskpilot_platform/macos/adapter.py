from __future__ import annotations

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import PlatformCapabilities
from deskpilot_platform.common.capture import MssScreenCapture
from deskpilot_platform.common.killswitch import GlobalKillSwitchMonitor
from deskpilot_platform.common.ocr import NoopOCRProvider
from deskpilot_platform.common.overlay import NoopOverlayService
from deskpilot_platform.common.overlay_factory import create_overlay_service
from deskpilot_platform.macos.accessibility import MacAXAccessibilityProvider
from deskpilot_platform.macos.input import MacInputExecutor
from deskpilot_platform.macos.ocr import create_macos_ocr_provider
from deskpilot_platform.macos.window_manager import MacWindowManager


class MacOSPlatformAdapter:
    """macOS platform adapter using AXUIElement, mss, pynput, and Tk overlay."""

    name = "macos"

    def __init__(
        self,
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
        headless: bool = False,
    ) -> None:
        self.accessibility = MacAXAccessibilityProvider()
        self.ocr = create_macos_ocr_provider()
        self.capture = MssScreenCapture()
        self.input = MacInputExecutor()
        self.windows = MacWindowManager()
        self.overlay = create_overlay_service(
            enable_overlay=enable_overlay,
            companion_config=companion_config,
            headless=headless,
        )
        self.kill_switch = GlobalKillSwitchMonitor()

    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            platform_name="macos",
            os_display="macOS (AXUIElement + Quartz/pynput)",
            accessibility=True,
            ocr=self.ocr.available,
            screen_capture=True,
            input_injection=True,
            overlay=not isinstance(self.overlay, NoopOverlayService),
            companion_widget=not isinstance(self.overlay, NoopOverlayService),
            kill_switch=True,
            notes="Requires macOS Accessibility & Screen Recording permissions.",
        )

    async def startup(self) -> None:
        self.overlay.start()

    async def shutdown(self) -> None:
        self.kill_switch.stop()
        self.overlay.stop()
