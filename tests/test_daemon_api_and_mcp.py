from __future__ import annotations

import json
from fastapi.testclient import TestClient
import pytest

from deskpilot_core.audit import InMemoryAuditStore
from deskpilot_daemon.app import create_app
from deskpilot_mcp.server import create_mcp_server


def test_daemon_rest_and_websocket_endpoints(tmp_config_store, mock_platform, fake_vlm) -> None:
    app = create_app(
        platform=mock_platform,
        config_store=tmp_config_store,
        audit_store=InMemoryAuditStore(),
        vlm_client=fake_vlm,
        enable_overlay=False,
    )

    with TestClient(app) as client:
        h = client.get("/api/v1/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        presets = client.get("/api/v1/vlm/presets")
        assert presets.status_code == 200
        provider_ids = [p["id"] for p in presets.json()["providers"]]
        assert "lmstudio" in provider_ids
        assert "lemonade" in provider_ids

        snippets = client.get("/api/v1/mcp/snippets")
        assert snippets.status_code == 200
        assert "antigravity_stdio" in snippets.json()["snippets"]

        insp = client.post(
            "/api/v1/perception/inspect",
            json={"mode": "auto", "include_screenshot": True},
        )
        assert insp.status_code == 200
        assert len(insp.json()["elements"]) == 4
        assert insp.json()["screenshot_b64"] is not None

        # Guide mode blocks click
        blocked = client.post(
            "/api/v1/actions/execute",
            json={"action": "click", "element_id": "e1"},
        )
        assert blocked.status_code == 200
        assert blocked.json()["status"] == "guide_only"

        # Toggle companion pet
        comp = client.post("/api/v1/companion/toggle", json={"enabled": False})
        assert comp.status_code == 200
        assert comp.json()["state"]["enabled"] is False

        # Windows, launch, clipboard, semantic routes
        wins = client.get("/api/v1/windows")
        assert wins.status_code == 200
        assert len(wins.json()["windows"]) == 2

        win_ctrl = client.post("/api/v1/windows/control", json={"action": "minimize", "target": "firefox"})
        assert win_ctrl.status_code == 200
        assert win_ctrl.json()["status"] == "guide_only"

        client.post("/api/v1/safety/mode", json={"mode": "act"})
        win_ctrl_ok = client.post("/api/v1/windows/control", json={"action": "minimize", "target": "firefox"})
        assert win_ctrl_ok.status_code == 200
        assert win_ctrl_ok.json()["ok"] is True

        click_t = client.post("/api/v1/actions/click-target", json={"target": "Save Draft"})
        assert click_t.status_code == 200
        assert click_t.json()["ok"] is True

        type_i = client.post("/api/v1/actions/type-into", json={"text": "test", "target": "Search Files", "press_enter": True})
        assert type_i.status_code == 200
        assert type_i.json()["ok"] is True

        launch_r = client.post("/api/v1/system/launch", json={"target": "notepad"})
        assert launch_r.status_code == 200
        assert launch_r.json()["ok"] is True

        clip_r = client.post("/api/v1/system/clipboard", json={"action": "read"})
        assert clip_r.status_code == 200
        assert clip_r.json()["ok"] is True

        desc_r = client.post("/api/v1/perception/describe", json={"prompt": "Summarize screen"})
        assert desc_r.status_code == 200
        assert "Fake OCR response" in desc_r.json()["answer"]

        client.post("/api/v1/safety/mode", json={"mode": "guide"})

        # WebSocket hello + live event
        with client.websocket_connect("/ws/events") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            client.post("/api/v1/safety/mode", json={"mode": "act"})
            ev = ws.receive_json()
            assert ev["type"] in ("safety.mode_changed", "audit.entry")

        # Built dashboard JS bundle must be served with JavaScript MIME type (even on Windows)
        from pathlib import Path

        assets_dir = Path("apps/dashboard/dist/assets")
        if assets_dir.is_dir():
            js_files = list(assets_dir.glob("*.js"))
            if js_files:
                js_resp = client.get(f"/assets/{js_files[0].name}")
                assert js_resp.status_code == 200
                assert "javascript" in js_resp.headers.get("content-type", "").lower()


@pytest.mark.asyncio
async def test_mcp_server_tools_execute_cleanly(deskpilot_service) -> None:
    mcp = create_mcp_server(deskpilot_service)
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "get_screen_state",
        "find_element",
        "list_windows",
        "control_window",
        "launch_or_open",
        "click_target",
        "type_into",
        "perform_action",
        "clipboard_action",
        "guide_user",
        "annotate_screen",
        "clear_overlay",
        "inspect_region",
        "describe_screen",
        "get_safety_status",
    }.issubset(tool_names)
    assert len(tool_names) == 17

    def _extract(res):
        if getattr(res, "structuredContent", None) is not None:
            return res.structuredContent
        return json.loads(res.content[0].text)

    state_data = _extract(await mcp.call_tool("get_screen_state", {"mode": "tree"}))
    assert state_data["element_count"] == 4

    safety_data = _extract(await mcp.call_tool("get_safety_status", {}))
    assert safety_data["mode"] == "guide"

    guide_data = _extract(
        await mcp.call_tool("guide_user", {"label": "Press Save", "element_id": "e1"})
    )
    assert guide_data["shown"] is True

    act_data = _extract(
        await mcp.call_tool("perform_action", {"action": "click", "element_id": "e1"})
    )
    assert act_data["status"] == "guide_only"


def test_streamable_http_mcp_and_remote_auth(tmp_config_store, mock_platform, fake_vlm) -> None:
    cfg = tmp_config_store.load()
    cfg.daemon.host = "0.0.0.0"
    cfg.daemon.auth_token = "secret-test-token"
    cfg.daemon.allowed_hosts = ["100.64.0.10"]
    cfg.daemon.mcp_stateless = True
    tmp_config_store.save(cfg)

    app = create_app(
        platform=mock_platform,
        config_store=tmp_config_store,
        audit_store=InMemoryAuditStore(),
        vlm_client=fake_vlm,
        enable_overlay=False,
    )

    init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0.1"},
        },
    }

    with TestClient(app, client=("100.64.0.20", 55123)) as client:
        # Unauthenticated remote caller is blocked with 401
        unauth = client.post(
            "/mcp/",
            json=init_payload,
            headers={
                "Host": "100.64.0.10:8765",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert unauth.status_code == 401

        # Authenticated remote caller without trailing slash (/mcp) also succeeds
        ok = client.post(
            "/mcp",
            json=init_payload,
            headers={
                "Host": "100.64.0.10:8765",
                "Authorization": "Bearer secret-test-token",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert ok.status_code == 200
        assert "deskpilot" in ok.text
