from __future__ import annotations

import importlib.util
import os

from deskpilot_core.config import CompanionConfig
from deskpilot_core.ports import OverlayRenderer
from deskpilot_platform.common.overlay import NoopOverlayService, TkOverlayService


def create_overlay_service(
    enable_overlay: bool = True,
    companion_config: CompanionConfig | None = None,
    headless: bool = False,
    backend: str = "auto",
) -> OverlayRenderer:
    """Select the richest available cross-platform overlay service with safe fallbacks."""
    if headless or os.environ.get("DESKPILOT_HEADLESS") == "1":
        return NoopOverlayService()

    env_override = os.environ.get("DESKPILOT_OVERLAY", "").strip().lower()
    requested = env_override or backend.strip().lower()

    if requested == "noop":
        return NoopOverlayService()

    if requested != "tk" and importlib.util.find_spec("PySide6") is not None:
        from deskpilot_platform.common.qt_overlay import QtOverlayService

        return QtOverlayService(
            enable_overlay=enable_overlay,
            companion_config=companion_config,
        )

    return TkOverlayService(
        enable_overlay=enable_overlay,
        companion_config=companion_config,
    )
