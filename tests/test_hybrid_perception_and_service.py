from __future__ import annotations

import pytest

from deskpilot_core.models import (
    ActionRequest,
    ActionType,
    BBox,
    CompanionMood,
    ElementSource,
    PerceptionMode,
    SafetyMode,
    UIElement,
    WindowActionRequest,
    WindowActionType,
    WindowContext,
)


@pytest.mark.asyncio
async def test_fast_path_skips_vlm_when_tree_sufficient(deskpilot_service, fake_vlm) -> None:
    res = await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO)
    assert not res.fallback_triggered
    assert len(res.elements) == 4
    assert fake_vlm.ground_calls == 0


@pytest.mark.asyncio
async def test_auto_fallback_triggers_on_sparse_tree_and_query_miss(
    deskpilot_service, mock_platform, fake_vlm
) -> None:
    fake_vlm.elements = [
        UIElement(
            id="v1",
            role="Button",
            name="Canvas Play",
            bbox=BBox(x=300, y=300, width=80, height=40),
            source=ElementSource.VLM,
        )
    ]
    # Query not present in tree -> triggers Tier-2 VLM fallback
    res = await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO, query="Canvas Play")
    assert res.fallback_triggered
    assert fake_vlm.ground_calls == 1
    assert any(el.name == "Canvas Play" for el in res.elements)

    # Sparse tree (< min_tree_elements) -> triggers fallback even without query
    mock_platform.accessibility.elements = []
    res2 = await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO)
    assert res2.fallback_triggered
    assert fake_vlm.ground_calls == 2


@pytest.mark.asyncio
async def test_compare_mode_returns_both_sources(deskpilot_service, fake_vlm) -> None:
    fake_vlm.elements = [
        UIElement(
            id="v1",
            role="Icon",
            name="Gear",
            bbox=BBox(x=900, y=20, width=32, height=32),
            source=ElementSource.VLM,
        )
    ]
    res = await deskpilot_service.inspect_screen(mode=PerceptionMode.COMPARE)
    assert res.mode_used == PerceptionMode.COMPARE
    assert len(res.elements) == 4
    assert len(res.vlm_elements) == 1


@pytest.mark.asyncio
async def test_guide_mode_allows_overlay_but_blocks_action(deskpilot_service, mock_platform) -> None:
    await deskpilot_service.inspect_screen(mode=PerceptionMode.TREE)
    ann = await deskpilot_service.show_overlay(label="Click Save", element_id="e1")
    assert ann.bbox is not None
    assert len(mock_platform.overlay.annotations) == 1

    action_res = await deskpilot_service.execute_action(
        ActionRequest(action=ActionType.CLICK, element_id="e1")
    )
    assert not action_res.ok
    assert action_res.status == "guide_only"
    assert len(mock_platform.input.executed) == 0


@pytest.mark.asyncio
async def test_act_mode_executes_and_verifies_action(deskpilot_service, mock_platform) -> None:
    await deskpilot_service.inspect_screen(mode=PerceptionMode.TREE)
    await deskpilot_service.set_safety_mode(SafetyMode.ACT)

    res = await deskpilot_service.execute_action(
        ActionRequest(action=ActionType.CLICK, element_id="e1", preview_overlay=False)
    )
    assert res.ok
    assert res.status == "executed"
    assert res.verification is not None
    assert res.verification.verified
    assert len(mock_platform.input.executed) == 1


@pytest.mark.asyncio
async def test_blacklisted_window_redacts_perception(deskpilot_service, mock_platform) -> None:
    mock_platform.accessibility.window = WindowContext(
        title="Unlock Vault", app_name="Bitwarden.exe"
    )
    res = await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO, include_screenshot=True)
    assert res.window.is_blacklisted
    assert res.elements == []
    assert res.screenshot_b64 is None


@pytest.mark.asyncio
async def test_kill_switch_sets_companion_mood_and_blocks_actions(
    deskpilot_service, mock_platform
) -> None:
    await deskpilot_service.set_safety_mode(SafetyMode.ACT)
    await deskpilot_service.trigger_kill_switch("test_stop")
    assert deskpilot_service.companion_state().mood == CompanionMood.KILLED

    res = await deskpilot_service.execute_action(ActionRequest(action=ActionType.CLICK, x=100, y=100))
    assert not res.ok
    assert res.status == "killed"


@pytest.mark.asyncio
async def test_window_control_launch_clipboard_and_semantic_actions(
    deskpilot_service, mock_platform, fake_vlm
) -> None:
    # Guide mode blocks window control, launch, and clipboard write
    win_blocked = await deskpilot_service.control_window(
        WindowActionRequest(action=WindowActionType.MINIMIZE, target="firefox")
    )
    assert not win_blocked.ok
    assert win_blocked.status == "guide_only"

    launch_blocked = await deskpilot_service.launch_or_open("notepad")
    assert not launch_blocked["ok"]
    assert launch_blocked["status"] == "guide_only"

    # Clipboard read works in non-blacklisted window
    clip_r = await deskpilot_service.clipboard_action("read")
    assert clip_r["ok"]
    assert clip_r["text"] == "hello from mock clipboard"

    # Switch to Act mode
    await deskpilot_service.set_safety_mode(SafetyMode.ACT)

    wins = await deskpilot_service.list_windows()
    assert len(wins) == 2

    win_ok = await deskpilot_service.control_window(
        WindowActionRequest(action=WindowActionType.MINIMIZE, target="firefox")
    )
    assert win_ok.ok
    assert win_ok.window is not None and win_ok.window.is_minimized

    launch_ok = await deskpilot_service.launch_or_open("https://example.com", kind="url")
    assert launch_ok["ok"]
    assert mock_platform.windows.launched[-1] == ("https://example.com", "url")

    clip_w = await deskpilot_service.clipboard_action("write", "copied text")
    assert clip_w["ok"]
    assert mock_platform.windows.clipboard == "copied text"

    # 1-step click_target (tree fast-path) & type_into (with clear + enter)
    click_res = await deskpilot_service.click_target("Publish")
    assert click_res.ok
    assert click_res.target_x == 620

    type_res = await deskpilot_service.type_into(
        text="hello world", target="Search Files", press_enter=True, clear_first=True
    )
    assert type_res.ok
    actions_ran = [item["action"] for item in mock_platform.input.executed]
    assert ActionType.TYPE in actions_ran
    assert ActionType.HOTKEY in actions_ran

    # Drag action
    drag_res = await deskpilot_service.execute_action(
        ActionRequest(action=ActionType.DRAG, x=10, y=20, to_x=200, to_y=300, preview_overlay=False)
    )
    assert drag_res.ok
    assert mock_platform.input.executed[-1]["to_x"] == 200
    assert mock_platform.input.executed[-1]["to_y"] == 300

    # Blacklisted window blocks control_window and clipboard read
    mock_platform.accessibility.window = WindowContext(title="Vault", app_name="1Password.exe")
    clip_redacted = await deskpilot_service.clipboard_action("read")
    assert not clip_redacted["ok"]
    assert clip_redacted["status"] == "blocked"


@pytest.mark.asyncio
async def test_toolbar_only_tree_triggers_vlm_fallback_and_describe_screen(
    deskpilot_service, mock_platform, fake_vlm
) -> None:
    # Simulate a browser whose 15 UIA elements are all trapped in the top 120px toolbar.
    mock_platform.accessibility.window = WindowContext(
        title="YouTube - Mozilla Firefox",
        app_name="firefox.exe",
        bbox=BBox(x=0, y=0, width=1920, height=1080),
    )
    mock_platform.accessibility.elements = [
        UIElement(
            id=f"e{i}",
            role="Button",
            name=f"ToolbarBtn{i}",
            bbox=BBox(x=i * 40, y=40, width=32, height=32),
            source=ElementSource.TREE,
        )
        for i in range(1, 16)
    ]
    fake_vlm.elements = [
        UIElement(
            id="v1",
            role="Hyperlink",
            name="Cool Video Title",
            bbox=BBox(x=300, y=420, width=320, height=180),
            source=ElementSource.VLM,
        )
    ]

    res = await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO)
    assert res.fallback_triggered
    assert "toolbar only" in (res.fallback_reason or "").lower()
    assert any(el.name == "Cool Video Title" for el in res.elements)

    desc = await deskpilot_service.describe_screen("What videos are visible?")
    assert "Fake OCR response" in desc["answer"]
    assert fake_vlm.region_calls == 1

    # Blacklisted window redacts describe_screen
    mock_platform.accessibility.window = WindowContext(title="Bitwarden", app_name="bitwarden.exe")
    blocked_desc = await deskpilot_service.describe_screen("Read screen")
    assert "Blocked" in blocked_desc["answer"]
