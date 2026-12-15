from __future__ import annotations

from importlib import metadata
import os
import sys
from typing import Any, Callable

from deskpilot_core.config import CompanionConfig
from deskpilot_core.ports import PlatformAdapter
from deskpilot_platform.linux.adapter import LinuxPlatformAdapter
from deskpilot_platform.macos.adapter import MacOSPlatformAdapter
from deskpilot_platform.mock.adapter import MockPlatformAdapter
from deskpilot_platform.windows.adapter import WindowsPlatformAdapter

AdapterFactory = Callable[..., PlatformAdapter]


class PlatformRegistry:
    """Extensible OS adapter registry supporting built-ins and entry-point plugins."""

    def __init__(self) -> None:
        self._factories: dict[str, AdapterFactory] = {
            "windows": WindowsPlatformAdapter,
            "macos": MacOSPlatformAdapter,
            "linux": LinuxPlatformAdapter,
            "mock": MockPlatformAdapter,
        }
        self._load_entry_points()

    def _load_entry_points(self) -> None:
        try:
            eps: Any = metadata.entry_points()
            group = eps.select(group="deskpilot.platforms") if hasattr(eps, "select") else eps.get("deskpilot.platforms", [])
            for ep in group:
                self._factories[ep.name.lower()] = ep.load()
        except Exception:
            pass

    def register(self, name: str, factory: AdapterFactory) -> None:
        self._factories[name.lower()] = factory

    def available(self) -> list[str]:
        return sorted(self._factories.keys())

    def resolve_name(self, name: str = "auto") -> str:
        env_override = os.environ.get("DESKPILOT_PLATFORM", "").strip().lower()
        target = env_override if (name == "auto" and env_override) else name.lower()
        if target != "auto":
            return target
        if sys.platform == "win32":
            return "windows"
        if sys.platform == "darwin":
            return "macos"
        return "linux"

    def create(
        self,
        name: str = "auto",
        enable_overlay: bool = True,
        companion_config: CompanionConfig | None = None,
        headless: bool | None = None,
    ) -> PlatformAdapter:
        resolved = self.resolve_name(name)
        factory = self._factories.get(resolved)
        if factory is None:
            raise ValueError(
                f"Unknown platform adapter '{resolved}'. Available: {', '.join(self.available())}"
            )
        is_headless = (
            headless if headless is not None else os.environ.get("DESKPILOT_HEADLESS") == "1"
        )
        return factory(
            enable_overlay=enable_overlay,
            companion_config=companion_config,
            headless=is_headless,
        )


def create_platform_adapter(
    name: str = "auto",
    enable_overlay: bool = True,
    companion_config: CompanionConfig | None = None,
    headless: bool | None = None,
) -> PlatformAdapter:
    """Convenience helper to create the active PlatformAdapter."""
    return PlatformRegistry().create(
        name=name,
        enable_overlay=enable_overlay,
        companion_config=companion_config,
        headless=headless,
    )
