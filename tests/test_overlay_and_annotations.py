from __future__ import annotations

import json
import os
import time

import pytest

from deskpilot_core.config import CompanionConfig
from deskpilot_core.models import (
    ActionRequest,
    ActionType,
    BBox,
    CompanionMood,
    ElementSource,
    GhostCursorEvent,
    KeycapEvent,
    OverlayAnnotation,
    SafetyMode,
    UIElement,
)
from deskpilot_mcp.server import create_mcp_server
from deskpilot_platform.common.overlay import NoopOverlayService
from deskpilot_platform.common.qt_overlay import QtOverlayService


def test_companion_and_overlay_models_defaults_and_extensions() -> None:
    cfg = CompanionConfig(
        label="Nova",
        theme="violet",
        avatar_path="/tmp/nova.png",
        show_ghost_cursor=True,
        show_keycap_hud=False,
    )
    assert cfg.label == "Nova"
    assert cfg.theme == "violet"
    assert cfg.show_ghost_cursor is True
    assert cfg.show_keycap_hud is False

    ann = OverlayAnnotation(
        style="note",
        title="Tip",
        label="Click Publish when ready",
        points=[(10, 20), (30, 40)],
        opacity=0.85,
        stroke_width=4,
        font_size=15,
    )
    assert ann.style == "note"
    assert ann.title == "Tip"
    assert ann.points == [(10, 20), (30, 40)]

    cur = GhostCursorEvent(x=100, y=200, action="click", label="Save")
    assert cur.action == "click"

    kc = KeycapEvent(keys=["ctrl", "k"], duration_ms=1200)
    assert kc.keys == ["ctrl", "k"]


@pytest.mark.asyncio
async def test_annotate_screen_and_clear_specific_id(deskpilot_service) -> None:
    await deskpilot_service.inspect_screen()  # cache element e1
    overlay: NoopOverlayService = deskpilot_service.platform.overlay

    res = await deskpilot_service.annotate_screen(
        items=[
            {"style": "spotlight", "element_id": "e1", "label": "Look here"},
            {"style": "highlight", "x": 500, "y": 500, "width": 250, "height": 50, "label": "Hi"},
            {"style": "freehand", "points": [[100, 100], [200, 150], [300, 200]], "color": "#22d3ee"},
            {"style": "note", "x": 600, "y": 200, "title": "DeskPilot", "label": "Hello AR!"},
        ],
        coord_space="norm1000",
        clear_existing=True,
    )
    assert res["drawn"] == 4
    assert len(overlay.annotations) == 4
    first_id = overlay.annotations[0].id
    assert overlay.annotations[0].style == "spotlight"
    assert overlay.annotations[0].bbox is not None
    # norm1000 x=500 on 1280x720 mock capture -> 640
    assert overlay.annotations[1].bbox is not None
    assert overlay.annotations[1].bbox.x == 640

    await deskpilot_service.clear_overlay(annotation_id=first_id)
    assert len(overlay.annotations) == 3
    assert all(a.id != first_id for a in overlay.annotations)

    await deskpilot_service.clear_overlay()
    assert overlay.annotations == []


@pytest.mark.asyncio
async def test_execute_action_emits_ghost_cursor_and_keycap_events(deskpilot_service) -> None:
    await deskpilot_service.set_safety_mode(SafetyMode.ACT)
    overlay: NoopOverlayService = deskpilot_service.platform.overlay
    overlay.cursor_events.clear()
    overlay.keycap_events.clear()

    click_res = await deskpilot_service.execute_action(
        ActionRequest(action=ActionType.CLICK, x=120, y=240, label="Test Click")
    )
    assert click_res.ok is True
    assert len(overlay.cursor_events) == 1
    assert overlay.cursor_events[0].x == 120
    assert overlay.cursor_events[0].y == 240
    assert overlay.cursor_events[0].action == "click"

    hk_res = await deskpilot_service.execute_action(
        ActionRequest(action=ActionType.HOTKEY, keys=["media_play_pause"])
    )
    assert hk_res.ok is True
    assert len(overlay.keycap_events) == 1
    assert overlay.keycap_events[0].keys == ["media_play_pause"]

    type_res = await deskpilot_service.execute_action(
        ActionRequest(action=ActionType.TYPE, text="Hello World")
    )
    assert type_res.ok is True
    assert len(overlay.keycap_events) == 2
    assert overlay.keycap_events[1].text == "Hello World"


@pytest.mark.asyncio
async def test_mcp_annotate_screen_tool(deskpilot_service) -> None:
    mcp = create_mcp_server(deskpilot_service)
    tools = await mcp.list_tools()
    assert len(tools) == 17
    assert "annotate_screen" in {t.name for t in tools}

    raw = await mcp.call_tool(
        "annotate_screen",
        {
            "items": [
                {"style": "circle", "x": 200, "y": 200, "width": 80, "height": 80, "label": "Ring"},
                {"style": "note", "x": 350, "y": 150, "title": "A", "label": "Floating"},
            ],
            "coord_space": "pixel",
            "clear_existing": True,
        },
    )
    data = getattr(raw, "structuredContent", None) or json.loads(raw.content[0].text)
    assert data["drawn"] == 2
    assert len(data["annotations"]) == 2


@pytest.mark.skipif(os.environ.get("CI") == "true", reason="Qt overlay subprocess smoke test requires an interactive desktop session")
def test_qt_overlay_subprocess_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DESKPILOT_HEADLESS", raising=False)
    service = QtOverlayService(
        enable_overlay=True,
        companion_config=CompanionConfig(label="NovaTest", theme="violet"),
    )
    service.start()
    try:
        assert service._proc is not None
        time.sleep(0.35)
        assert service._proc.poll() is None, "Qt overlay helper process exited unexpectedly"
        service.set_companion_state(CompanionMood.THINKING, "Testing...", SafetyMode.ACT, False)
        service.show_annotations(
            [
                OverlayAnnotation(style="circle", point=(120, 120), label="Smoke"),
                OverlayAnnotation(style="note", title="Nova", label="Smoke Note", point=(220, 220)),
                OverlayAnnotation(
                    style="note",
                    title="Anchored",
                    label="Placed beside target box with leader line",
                    bbox=BBox(x=180, y=320, width=180, height=44),
                ),
                OverlayAnnotation(
                    style="arrow",
                    label="Edge Arrow",
                    bbox=BBox(x=520, y=260, width=140, height=42),
                ),
            ]
        )
        service.show_cursor_action(GhostCursorEvent(x=160, y=180, action="click", label="Demo"))
        service.show_keycap(KeycapEvent(keys=["ctrl", "k"], duration_ms=500))
        time.sleep(0.25)
        assert service._proc.poll() is None
        service.clear_annotations()
    finally:
        proc = service._proc
        service.stop()
        if proc is not None:
            assert proc.returncode == 0


@pytest.mark.asyncio
async def test_annotate_screen_and_guide_user_semantic_target_grounding(deskpilot_service) -> None:
    overlay: NoopOverlayService = deskpilot_service.platform.overlay

    # Valid target in mock accessibility tree ("Save Draft" -> x=40, y=60, width=140, height=38)
    res = await deskpilot_service.annotate_screen(
        items=[{"style": "highlight", "target": "Save Draft", "label": "Here"}],
        clear_existing=True,
    )
    assert res["drawn"] == 1
    assert res["unmatched_targets"] == []
    assert overlay.annotations[0].bbox == BBox(x=40, y=60, width=140, height=38)

    # Non-existent target must NOT draw bogus overlay at (0,0)
    overlay.annotations.clear()
    deskpilot_service.vlm.elements = []
    miss = await deskpilot_service.annotate_screen(
        items=[{"style": "circle", "target": "NonExistentTarget999", "label": "Missing"}],
        clear_existing=True,
    )
    assert miss["drawn"] == 0
    assert miss["unmatched_targets"] == ["NonExistentTarget999"]
    assert overlay.annotations == []

    # guide_user with semantic target="Publish" (x=560, y=60, width=120, height=38)
    ann = await deskpilot_service.show_overlay(label="Click Publish", target="Publish")
    assert ann.bbox == BBox(x=560, y=60, width=120, height=38)


@pytest.mark.asyncio
async def test_oversized_root_container_ignored_and_falls_back_to_vlm(deskpilot_service) -> None:
    # Simulate an Electron/Chromium root container covering >=85% of window matching query text
    deskpilot_service.platform.accessibility.elements = [
        UIElement(
            id="e_root",
            role="Pane",
            name="Save Draft",
            bbox=BBox(x=0, y=0, width=1280, height=720),
            source=ElementSource.TREE,
        )
    ]
    deskpilot_service.vlm.elements = [
        UIElement(
            id="v1",
            role="Button",
            name="Save Draft",
            bbox=BBox(x=300, y=410, width=110, height=36),
            source=ElementSource.VLM,
            confidence=0.96,
        )
    ]

    el, res = await deskpilot_service.find_element(target="Save Draft")
    assert res.fallback_triggered is True
    assert el is not None
    assert el.id == "v1"
    assert el.bbox == BBox(x=300, y=410, width=110, height=36)
