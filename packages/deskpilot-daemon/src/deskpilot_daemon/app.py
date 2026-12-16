from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
import hmac
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

# Windows Registry often maps .js to text/plain, which blocks ES module scripts in browsers.
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from deskpilot_core.config import CompanionConfig, ConfigStore, DeskPilotConfig, default_data_dir
from deskpilot_core.models import (
    ActionRequest,
    ActionType,
    BBox,
    CompanionMood,
    PerceptionMode,
    SafetyMode,
    WindowActionRequest,
)
from deskpilot_core.ports import AuditSink, PlatformAdapter, VLMProvider
from deskpilot_mcp.server import create_mcp_server
from deskpilot_perception.service import DeskPilotService
from deskpilot_perception.vlm.presets import GROUNDING_TEMPLATES, PROVIDER_PRESETS
from deskpilot_platform.registry import create_platform_adapter
from deskpilot_daemon.snippets import build_mcp_snippets
from deskpilot_voice.manager import VoiceManager


class InspectRequest(BaseModel):
    mode: PerceptionMode = PerceptionMode.AUTO
    query: str | None = None
    max_elements: int = 60
    include_diff: bool = True
    include_screenshot: bool = False
    compact: bool = False


class FindRequest(BaseModel):
    target: str
    mode: PerceptionMode = PerceptionMode.AUTO


class RegionRequest(BaseModel):
    x: int
    y: int
    width: int
    height: int
    prompt: str = "Read all text and describe UI elements visible in this region."


class VisualStepRequest(BaseModel):
    goal: str
    execute: bool = True


class DescribeScreenRequest(BaseModel):
    prompt: str = (
        "Describe what is currently visible on the user's screen, including web page content, "
        "video titles, text, and interactive controls."
    )


class OverlayShowRequest(BaseModel):
    label: str = "Target"
    element_id: str | None = None
    target: str | None = None
    x: int | None = None
    y: int | None = None
    width: int = 0
    height: int = 0
    style: str = "box"
    color: str | None = None
    duration_ms: int | None = None


class AnnotateScreenRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)
    coord_space: str = "pixel"
    clear_existing: bool = False


class CompanionAvatarRequest(BaseModel):
    filename: str
    data_b64: str


class SafetyModeRequest(BaseModel):
    mode: SafetyMode


class KillSwitchRequest(BaseModel):
    reason: str = "manual_dashboard"


class BlacklistUpdateRequest(BaseModel):
    blacklist_apps: list[str] = Field(default_factory=list)
    blacklist_title_patterns: list[str] = Field(default_factory=list)


class CompanionToggleRequest(BaseModel):
    enabled: bool


class CompanionMoodRequest(BaseModel):
    mood: CompanionMood
    status_text: str = ""


class ClickTargetRequest(BaseModel):
    target: str
    action: ActionType = ActionType.CLICK
    mode: PerceptionMode = PerceptionMode.AUTO


class TypeIntoRequest(BaseModel):
    text: str
    target: str | None = None
    press_enter: bool = False
    clear_first: bool = False
    mode: PerceptionMode = PerceptionMode.AUTO


class LaunchRequest(BaseModel):
    target: str
    kind: str = "auto"


class ClipboardRequest(BaseModel):
    action: str = "read"
    text: str | None = None


class VoicePttRequest(BaseModel):
    active: bool


class VoiceTextRequest(BaseModel):
    text: str


class VoiceCliLoginRequest(BaseModel):
    provider: str


def _resolve_dashboard_dir() -> Path | None:
    env_dir = os.environ.get("DESKPILOT_DASHBOARD_DIR")
    if env_dir:
        p = Path(env_dir).expanduser().resolve()
        if p.is_dir():
            return p

    if getattr(sys, "frozen", False):
        frozen_candidates = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            frozen_candidates.append(Path(meipass) / "dashboard_dist")
        frozen_candidates.append(Path(sys.executable).resolve().parent / "dashboard_dist")
        for cand in frozen_candidates:
            if (cand / "index.html").is_file():
                return cand

    # Walk upwards from this file to locate apps/dashboard/dist in a repo checkout.
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "apps" / "dashboard" / "dist"
        if (candidate / "index.html").is_file():
            return candidate
    return None


def create_app(
    service: DeskPilotService | None = None,
    platform: PlatformAdapter | None = None,
    config_store: ConfigStore | None = None,
    audit_store: AuditSink | None = None,
    vlm_client: VLMProvider | None = None,
    platform_name: str = "auto",
    enable_overlay: bool = True,
    enable_companion: bool | None = None,
    voice_manager: VoiceManager | None = None,
) -> FastAPI:
    """Create the DeskPilot FastAPI application with REST, WebSocket, MCP, and Dashboard SPA."""
    cfg_store = config_store or ConfigStore()
    cfg = cfg_store.load()
    if enable_companion is not None:
        cfg.companion.enabled = enable_companion

    if service is None:
        resolved_platform = platform or create_platform_adapter(
            name=platform_name,
            enable_overlay=enable_overlay,
            companion_config=cfg.companion,
        )
        dp_service = DeskPilotService(
            platform=resolved_platform,
            config_store=cfg_store,
            audit_store=audit_store,
            vlm_client=vlm_client,
        )
        dp_service.config = cfg
    else:
        dp_service = service

    allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", "testserver", "testserver:*"]
    daemon_cfg = dp_service.config.daemon
    if daemon_cfg.host not in ("", "0.0.0.0", "::"):
        allowed_hosts.extend([daemon_cfg.host, f"{daemon_cfg.host}:*"])
    for h in daemon_cfg.allowed_hosts:
        h_clean = h.strip()
        if not h_clean:
            continue
        allowed_hosts.append(h_clean)
        if ":" not in h_clean:
            allowed_hosts.append(f"{h_clean}:*")
    allowed_hosts = list(dict.fromkeys(allowed_hosts))

    mcp_server = create_mcp_server(dp_service)
    v_mgr = voice_manager or VoiceManager(dp_service)
    dp_service.set_voice_toggle_handler(v_mgr.toggle_listening)
    mcp_http_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=daemon_cfg.mcp_stateless,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
        ),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await dp_service.start()
        if dp_service.config.voice.enabled:
            try:
                await v_mgr.start()
            except Exception:
                pass
        async with mcp_server.session_manager.run():
            yield
        await v_mgr.stop()
        await dp_service.stop()

    app = FastAPI(
        title="DeskPilot Daemon API",
        version="0.1.0",
        description="Local-first hybrid computer-use daemon, dashboard API, and MCP host.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def remote_bearer_auth(request: Request, call_next: Any):
        token = dp_service.config.daemon.auth_token
        path = request.url.path
        if token and (
            path.startswith("/mcp") or (path.startswith("/api/") and path != "/api/v1/health")
        ):
            client_host = request.client.host if request.client else ""
            if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
                auth_header = request.headers.get("authorization", "")
                expected = f"Bearer {token}"
                if not hmac.compare_digest(auth_header, expected):
                    return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        return await call_next(request)
    app.state.service = dp_service
    app.state.mcp_server = mcp_server
    app.state.voice_manager = v_mgr

    @app.get("/api/v1/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.2.0",
            "capabilities": dp_service.capabilities().model_dump(mode="json"),
            "safety": dp_service.safety.snapshot(),
            "companion": dp_service.companion_state().model_dump(mode="json"),
            "voice": v_mgr.status().model_dump(mode="json"),
        }

    @app.get("/api/v1/config")
    async def get_config() -> dict[str, Any]:
        return dp_service.config.model_dump(mode="json")

    @app.put("/api/v1/config")
    async def put_config(payload: DeskPilotConfig) -> dict[str, Any]:
        saved = await dp_service.update_config(payload)
        await v_mgr.update_config(saved)
        return saved.model_dump(mode="json")

    @app.get("/api/v1/vlm/presets")
    async def get_vlm_presets() -> dict[str, Any]:
        return {
            "providers": [
                {
                    "id": p.id,
                    "name": p.name,
                    "base_url": p.base_url,
                    "default_model": p.default_model,
                    "suggested_models": list(p.suggested_models),
                    "notes": p.notes,
                }
                for p in PROVIDER_PRESETS.values()
            ],
            "templates": [
                {
                    "id": t.id,
                    "name": t.name,
                    "coordinate_mode": t.coordinate_mode,
                    "system_prompt": t.system_prompt,
                    "user_prompt_all": t.user_prompt_all,
                    "user_prompt_target": t.user_prompt_target,
                }
                for t in GROUNDING_TEMPLATES.values()
            ],
        }

    @app.post("/api/v1/vlm/test")
    async def test_vlm() -> dict[str, Any]:
        res = await dp_service.test_vlm_connection()
        return res.model_dump(mode="json")

    @app.get("/api/v1/vlm/models")
    async def list_vlm_models() -> dict[str, Any]:
        try:
            models = await dp_service.list_vlm_models()
            return {"ok": True, "models": models}
        except Exception as exc:
            return {"ok": False, "models": [], "error": str(exc)}

    @app.post("/api/v1/perception/inspect")
    async def inspect_screen(req: InspectRequest) -> dict[str, Any]:
        res = await dp_service.inspect_screen(
            mode=req.mode,
            query=req.query,
            max_elements=req.max_elements,
            include_diff=req.include_diff,
            include_screenshot=req.include_screenshot,
        )
        if req.compact:
            return res.to_compact_mcp_dict()
        return res.model_dump(mode="json")

    @app.post("/api/v1/perception/find")
    async def find_element(req: FindRequest) -> dict[str, Any]:
        el, res = await dp_service.find_element(target=req.target, mode=req.mode)
        return {
            "found": el is not None,
            "element": el.to_compact_dict() if el else None,
            "window": res.window.title,
            "mode_used": res.mode_used.value,
            "fallback_triggered": res.fallback_triggered,
            "timings_ms": res.timings.model_dump(mode="json"),
        }

    @app.post("/api/v1/perception/region")
    async def inspect_region(req: RegionRequest) -> dict[str, Any]:
        bbox = BBox(x=req.x, y=req.y, width=max(8, req.width), height=max(8, req.height))
        return await dp_service.inspect_region(bbox=bbox, prompt=req.prompt)

    @app.post("/api/v1/perception/capture")
    async def capture_screen(max_dim: int = 1280) -> dict[str, Any]:
        return await dp_service.capture_screen(max_dim=max_dim)

    @app.post("/api/v1/perception/visual-step")
    async def visual_step(req: VisualStepRequest) -> dict[str, Any]:
        return await dp_service.visual_step(goal=req.goal, execute=req.execute)

    @app.post("/api/v1/perception/describe")
    async def describe_screen(req: DescribeScreenRequest) -> dict[str, Any]:
        return await dp_service.describe_screen(prompt=req.prompt)

    @app.get("/api/v1/perception/ocr")
    async def ocr_status() -> dict[str, Any]:
        return {
            "available": dp_service.platform.ocr.available,
            "engine": dp_service.platform.ocr.engine_name,
            "enabled": dp_service.config.perception.ocr_enabled,
            "language": dp_service.config.perception.ocr_language,
            "available_languages": dp_service.platform.ocr.available_languages(),
        }

    @app.post("/api/v1/perception/ocr/refresh")
    async def ocr_refresh() -> dict[str, Any]:
        refresher = getattr(dp_service.platform.ocr, "refresh_languages", None)
        langs = refresher() if callable(refresher) else dp_service.platform.ocr.available_languages()
        dp_service.perception._ocr_cache_lang = ""
        dp_service.perception._ocr_cache_elements = []
        return {
            "available": dp_service.platform.ocr.available,
            "engine": dp_service.platform.ocr.engine_name,
            "enabled": dp_service.config.perception.ocr_enabled,
            "language": dp_service.config.perception.ocr_language,
            "available_languages": langs,
        }

    @app.post("/api/v1/system/open-language-settings")
    async def open_language_settings(request: Request) -> dict[str, Any]:
        client_host = request.client.host if request.client else ""
        if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            raise HTTPException(status_code=403, detail="Localhost only")
        if sys.platform == "win32":
            try:
                os.startfile("ms-settings:regionlanguage")  # type: ignore[attr-defined]
                return {"ok": True, "message": "Opened Windows Language & Region settings."}
            except Exception as exc:
                return {"ok": False, "message": f"Could not open settings: {exc}"}
        if sys.platform == "darwin":
            try:
                subprocess.Popen(["open", "x-apple.systempreferences:com.apple.Localization-Settings.extension"])
                return {"ok": True, "message": "Opened macOS Language & Region settings."}
            except Exception as exc:
                return {"ok": False, "message": f"Could not open settings: {exc}"}
        return {
            "ok": False,
            "message": "Install language packs via terminal, e.g.: sudo apt install tesseract-ocr tesseract-ocr-ell",
        }

    @app.post("/api/v1/overlay/show")
    async def overlay_show(req: OverlayShowRequest) -> dict[str, Any]:
        try:
            ann = await dp_service.show_overlay(
                label=req.label,
                element_id=req.element_id,
                x=req.x,
                y=req.y,
                width=req.width,
                height=req.height,
                style=req.style,
                color=req.color,
                duration_ms=req.duration_ms,
                target=req.target,
            )
            return {"shown": True, "annotation": ann.model_dump(mode="json")}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/overlay/annotate")
    async def overlay_annotate(req: AnnotateScreenRequest) -> dict[str, Any]:
        return await dp_service.annotate_screen(
            items=req.items,
            coord_space=req.coord_space,
            clear_existing=req.clear_existing,
        )

    @app.post("/api/v1/overlay/cursor-demo")
    async def overlay_cursor_demo() -> dict[str, Any]:
        return await dp_service.demo_cursor_showcase()

    @app.post("/api/v1/overlay/clear")
    async def overlay_clear() -> dict[str, Any]:
        await dp_service.clear_overlay()
        return {"cleared": True}

    @app.delete("/api/v1/overlay")
    async def overlay_delete(annotation_id: str | None = None) -> dict[str, Any]:
        await dp_service.clear_overlay(annotation_id=annotation_id)
        return {"cleared": True, "annotation_id": annotation_id}

    @app.get("/api/v1/companion/state")
    async def companion_state() -> dict[str, Any]:
        return {
            "state": dp_service.companion_state().model_dump(mode="json"),
            "config": dp_service.config.companion.model_dump(mode="json"),
        }

    @app.post("/api/v1/companion/toggle")
    async def companion_toggle(req: CompanionToggleRequest) -> dict[str, Any]:
        new_cfg = dp_service.config.companion.model_copy(update={"enabled": req.enabled})
        await dp_service.update_companion_config(new_cfg)
        return {
            "state": dp_service.companion_state().model_dump(mode="json"),
            "config": dp_service.config.companion.model_dump(mode="json"),
        }

    @app.put("/api/v1/companion/config")
    async def companion_config(req: CompanionConfig) -> dict[str, Any]:
        await dp_service.update_companion_config(req)
        return {
            "state": dp_service.companion_state().model_dump(mode="json"),
            "config": dp_service.config.companion.model_dump(mode="json"),
        }

    @app.post("/api/v1/companion/mood")
    async def companion_mood(req: CompanionMoodRequest) -> dict[str, Any]:
        state = await dp_service.set_companion_mood_preview(req.mood, req.status_text)
        return state.model_dump(mode="json")

    @app.post("/api/v1/companion/avatar")
    async def companion_avatar_upload(req: CompanionAvatarRequest) -> dict[str, Any]:
        ext = Path(req.filename).suffix.lower()
        if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise HTTPException(status_code=400, detail="Unsupported image format (use png, jpg, or webp).")
        raw_b64 = req.data_b64.split(",", 1)[-1]
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid base64 image payload.") from exc
        if len(raw_bytes) > 4 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Avatar image exceeds 4 MB limit.")
        target_path = dp_service.config_store.path.parent / f"companion_avatar{ext}"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(raw_bytes)
        new_cfg = dp_service.config.companion.model_copy(update={"avatar_path": str(target_path)})
        await dp_service.update_companion_config(new_cfg)
        return {
            "state": dp_service.companion_state().model_dump(mode="json"),
            "config": dp_service.config.companion.model_dump(mode="json"),
        }

    @app.delete("/api/v1/companion/avatar")
    async def companion_avatar_clear() -> dict[str, Any]:
        old = dp_service.config.companion.avatar_path
        if old:
            try:
                p = Path(old)
                if p.is_file() and p.parent == dp_service.config_store.path.parent:
                    p.unlink()
            except Exception:
                pass
        new_cfg = dp_service.config.companion.model_copy(update={"avatar_path": ""})
        await dp_service.update_companion_config(new_cfg)
        return {
            "state": dp_service.companion_state().model_dump(mode="json"),
            "config": dp_service.config.companion.model_dump(mode="json"),
        }

    @app.post("/api/v1/actions/execute")
    async def execute_action(req: ActionRequest) -> dict[str, Any]:
        res = await dp_service.execute_action(req)
        return res.model_dump(mode="json")

    @app.post("/api/v1/actions/click-target")
    async def click_target(req: ClickTargetRequest) -> dict[str, Any]:
        res = await dp_service.click_target(
            target=req.target, action=req.action, mode=req.mode
        )
        return res.model_dump(mode="json")

    @app.post("/api/v1/actions/type-into")
    async def type_into(req: TypeIntoRequest) -> dict[str, Any]:
        res = await dp_service.type_into(
            text=req.text,
            target=req.target,
            press_enter=req.press_enter,
            clear_first=req.clear_first,
            mode=req.mode,
        )
        return res.model_dump(mode="json")

    @app.get("/api/v1/windows")
    async def list_windows() -> dict[str, Any]:
        wins = await dp_service.list_windows()
        return {"windows": [w.model_dump(mode="json") for w in wins]}

    @app.post("/api/v1/windows/control")
    async def control_window(req: WindowActionRequest) -> dict[str, Any]:
        res = await dp_service.control_window(req)
        return res.model_dump(mode="json")

    @app.post("/api/v1/system/launch")
    async def launch_or_open(req: LaunchRequest) -> dict[str, Any]:
        return await dp_service.launch_or_open(target=req.target, kind=req.kind)

    @app.post("/api/v1/system/clipboard")
    async def clipboard_action(req: ClipboardRequest) -> dict[str, Any]:
        return await dp_service.clipboard_action(action=req.action, text=req.text)

    @app.get("/api/v1/safety/status")
    async def safety_status() -> dict[str, Any]:
        return dp_service.safety.snapshot()

    @app.post("/api/v1/safety/mode")
    async def set_safety_mode(req: SafetyModeRequest) -> dict[str, Any]:
        return await dp_service.set_safety_mode(req.mode)

    @app.post("/api/v1/safety/kill-switch/trigger")
    async def trigger_kill_switch(req: KillSwitchRequest) -> dict[str, Any]:
        return await dp_service.trigger_kill_switch(req.reason)

    @app.post("/api/v1/safety/kill-switch/reset")
    async def reset_kill_switch() -> dict[str, Any]:
        return await dp_service.reset_kill_switch()

    @app.put("/api/v1/safety/blacklist")
    async def update_blacklist(req: BlacklistUpdateRequest) -> dict[str, Any]:
        return await dp_service.update_blacklist(
            apps=req.blacklist_apps,
            title_patterns=req.blacklist_title_patterns,
        )

    @app.get("/api/v1/audit")
    async def get_audit(
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        category: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        entries = await dp_service.audit.query(
            limit=limit, offset=offset, category=category, status=status
        )
        return {"entries": [e.model_dump(mode="json") for e in entries]}

    @app.delete("/api/v1/audit")
    async def clear_audit() -> dict[str, Any]:
        await dp_service.audit.clear()
        return {"cleared": True}

    @app.get("/api/v1/mcp/snippets")
    async def get_mcp_snippets() -> dict[str, Any]:
        return {
            "snippets": build_mcp_snippets(
                host=dp_service.config.daemon.host,
                port=dp_service.config.daemon.port,
            )
        }

    @app.get("/api/v1/voice/status")
    async def voice_status() -> dict[str, Any]:
        data = v_mgr.status().model_dump(mode="json")
        try:
            from deskpilot_voice.backends.cli_bridge import CLI_USAGE_STATS
            data["cli_usage"] = dict(CLI_USAGE_STATS)
        except Exception:
            data["cli_usage"] = {}
        return data

    @app.get("/api/v1/voice/capabilities")
    async def voice_capabilities(refresh: bool = False) -> dict[str, Any]:
        return v_mgr.capabilities(force_refresh=refresh)

    @app.post("/api/v1/voice/start")
    async def voice_start() -> dict[str, Any]:
        try:
            st = await v_mgr.start()
            return st.model_dump(mode="json")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/v1/voice/stop")
    async def voice_stop() -> dict[str, Any]:
        st = await v_mgr.stop()
        return st.model_dump(mode="json")

    @app.post("/api/v1/voice/ptt")
    async def voice_ptt(req: VoicePttRequest) -> dict[str, Any]:
        try:
            st = await v_mgr.set_ptt(req.active)
            return st.model_dump(mode="json")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/v1/voice/toggle")
    async def voice_toggle() -> dict[str, Any]:
        st = await v_mgr.toggle_listening()
        return st.model_dump(mode="json")

    @app.post("/api/v1/voice/text")
    async def voice_text(req: VoiceTextRequest) -> dict[str, Any]:
        try:
            st = await v_mgr.send_text(req.text)
            return st.model_dump(mode="json")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/v1/voice/interrupt")
    async def voice_interrupt() -> dict[str, Any]:
        st = await v_mgr.interrupt()
        return st.model_dump(mode="json")

    @app.post("/api/v1/voice/test-audio")
    async def voice_test_audio() -> dict[str, Any]:
        return await v_mgr.test_audio()

    @app.post("/api/v1/voice/cli-login")
    async def voice_cli_login(req: VoiceCliLoginRequest) -> dict[str, Any]:
        res = v_mgr.open_cli_login(req.provider)
        if not res["ok"]:
            raise HTTPException(status_code=400, detail=res["message"])
        return res

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        await websocket.accept()
        queue = dp_service.events.subscribe("*")
        try:
            await websocket.send_json(
                {
                    "type": "hello",
                    "payload": {
                        "safety": dp_service.safety.snapshot(),
                        "companion": dp_service.companion_state().model_dump(mode="json"),
                        "voice": v_mgr.status().model_dump(mode="json"),
                    },
                }
            )
            while True:
                event = await queue.get()
                await websocket.send_json(event.model_dump(mode="json"))
        except WebSocketDisconnect:
            pass
        except asyncio.CancelledError:
            pass
        finally:
            dp_service.events.unsubscribe(queue, "*")

    # Register Streamable HTTP MCP routes directly at /mcp and /mcp/ before the SPA catch-all.
    from starlette.routing import Route

    for route in mcp_http_app.routes:
        app.router.routes.append(route)
        if getattr(route, "path", None) == "/mcp":
            app.router.routes.append(
                Route("/mcp/", endpoint=route.endpoint, methods=route.methods)
            )

    dashboard_dir = _resolve_dashboard_dir()
    if dashboard_dir is not None:
        assets_dir = dashboard_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="dashboard-assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> FileResponse:
            candidate = (dashboard_dir / full_path).resolve()
            if full_path and candidate.is_file() and dashboard_dir in candidate.parents:
                return FileResponse(str(candidate))
            return FileResponse(str(dashboard_dir / "index.html"))
    else:

        @app.get("/", include_in_schema=False)
        async def dashboard_placeholder() -> HTMLResponse:
            return HTMLResponse(
                "<html><body style='font-family:sans-serif;background:#0f172a;color:#e2e8f0;padding:2rem'>"
                "<h1>DeskPilot Daemon Running</h1>"
                "<p>Dashboard static bundle not built yet. Run <code>npm run build</code> inside "
                "<code>apps/dashboard</code> or open <code>/docs</code> for API docs.</p>"
                "</body></html>"
            )

    return app
