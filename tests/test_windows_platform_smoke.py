from __future__ import annotations

import os
import sys
import pytest


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("CI") == "true", reason="Windows-only live UIA & mss smoke test requires interactive desktop")
@pytest.mark.asyncio
async def test_windows_live_uia_and_capture_smoke() -> None:
    from deskpilot_platform.windows.adapter import WindowsPlatformAdapter

    adapter = WindowsPlatformAdapter(enable_overlay=False, headless=True)
    await adapter.startup()
    try:
        diff = await adapter.capture.compute_diff()
        assert diff.screen_width > 0
        assert diff.screen_height > 0

        win, els = await adapter.accessibility.get_active_window_tree(
            max_elements=20, max_depth=4, timeout_ms=800
        )
        assert win.title != ""
        assert isinstance(els, list)

        wins = await adapter.windows.list_windows()
        assert isinstance(wins, list)
        assert len(wins) >= 1
    finally:
        await adapter.shutdown()
