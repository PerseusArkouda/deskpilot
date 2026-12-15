from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from deskpilot_core.models import (
    ActionRequest,
    ActionType,
    BBox,
    PerceptionMode,
    WindowActionRequest,
    WindowActionType,
)
from deskpilot_perception.service import DeskPilotService

DEFAULT_VOICE_SYSTEM_PROMPT = (
    "You are DeskPilot, a helpful, concise, real-time desktop voice companion. "
    "You can see the user's screen via DeskPilot perception tools, draw visual highlights/notes/arrows "
    "on screen with guide_user or annotate_screen, control windows with control_window, launch apps/URLs "
    "with launch_or_open, and act safely with click_target, type_into, and perform_action. "
    "Keep spoken replies short, natural, and conversational. Answer in the same language the user speaks. "
    "When pointing at screen elements, always pass target='<exact visible text or element description>' "
    "instead of guessing x/y coordinates. "
    "MOUSE-FIRST POLICY: Prefer mouse interactions (click_target, perform_action move/click/drag/scroll) and control_window over keyboard shortcuts so behavior stays reliable across Windows, macOS, and Linux regardless of focus. Reserve keyboard input for typing text (type_into) or when the user explicitly requests a key/shortcut. "
    "If click_target returns status='offscreen', click the app's tab/search button (e.g. 'Search and manage tabs'), type a short keyword with type_into(text='...', press_enter=False) (omit target when the search box auto-focuses), and click 'Switch to Tab' or the matching dropdown item from 'Revealed controls' (only use down+enter if no clickable item is exposed). Verify post_window_title changed before moving on. "
    "Video/media players and modern web apps auto-hide controls (play/pause, mute, volume slider, timeline) until hovered: hover the player or Mute/Speaker button first (e.g. perform_action(action='move', target='Mute') or move over the lower-left player bar) to reveal the hidden player controls, then call find_element(target='volume slider', mode='vision') (or click_target with mode='vision') to get exact coordinates for click/drag (do NOT use inspect_region to locate clickable controls since it returns no coordinates) and NEVER send OS media keys like media_play_pause (which trigger background tabs) or letter hotkeys. Always inspect 'Revealed controls' in action responses to finish multi-step adjustments immediately."
)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def _to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert lowercase JSON Schema types to Gemini FunctionDeclaration schema."""
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k == "type" and isinstance(v, str):
            out[k] = v.upper()
        elif k == "properties" and isinstance(v, dict):
            out[k] = {pk: _to_gemini_schema(pv) for pk, pv in v.items() if isinstance(pv, dict)}
        elif k == "items" and isinstance(v, dict):
            out[k] = _to_gemini_schema(v)
        else:
            out[k] = v
    return out


class DeskPilotToolRegistry:
    """Exposes all 15 DeskPilot tools to Gemini Live, OpenAI-compatible Local LLMs, and Voice Backends."""

    def __init__(self, service: DeskPilotService) -> None:
        self._service = service
        self._specs: dict[str, ToolSpec] = {spec.name: spec for spec in self._build_specs()}

    @property
    def tool_names(self) -> list[str]:
        return list(self._specs.keys())

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                },
            }
            for spec in self._specs.values()
        ]

    def to_gemini_function_declarations(self) -> list[Any]:
        from google.genai import types

        decls = []
        for spec in self._specs.values():
            decls.append(
                types.FunctionDeclaration(
                    name=spec.name,
                    description=spec.description,
                    behavior="NON_BLOCKING",
                    parameters=_to_gemini_schema(spec.parameters),
                )
            )
        return decls

    async def execute(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        spec = self._specs.get(name)
        if spec is None:
            return {"ok": False, "error": f"Unknown tool: {name}"}
        try:
            return await spec.handler(dict(arguments or {}))
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _build_specs(self) -> list[ToolSpec]:
        svc = self._service

        async def _get_screen_state(args: dict[str, Any]) -> dict[str, Any]:
            mode = PerceptionMode(str(args.get("mode", "auto")).lower())
            res = await svc.inspect_screen(
                mode=mode,
                query=args.get("query"),
                max_elements=int(args.get("max_elements", 50)),
                include_diff=bool(args.get("include_diff", True)),
                include_screenshot=False,
            )
            return res.to_compact_mcp_dict()

        async def _find_element(args: dict[str, Any]) -> dict[str, Any]:
            mode = PerceptionMode(str(args.get("mode", "auto")).lower())
            el, res = await svc.find_element(target=str(args["target"]), mode=mode)
            return {
                "found": el is not None,
                "element": el.to_compact_dict() if el else None,
                "window": res.window.title,
                "mode_used": res.mode_used.value,
                "fallback_triggered": res.fallback_triggered,
            }

        async def _list_windows(_args: dict[str, Any]) -> dict[str, Any]:
            wins = await svc.list_windows()
            return {"windows": [w.model_dump(mode="json") for w in wins]}

        async def _control_window(args: dict[str, Any]) -> dict[str, Any]:
            req = WindowActionRequest(
                action=WindowActionType(str(args["action"]).lower()),
                target=args.get("target"),
            )
            res = await svc.control_window(req)
            return res.model_dump(mode="json")

        async def _launch_or_open(args: dict[str, Any]) -> dict[str, Any]:
            return await svc.launch_or_open(
                target=str(args["target"]),
                kind=str(args.get("kind", "auto")),
            )

        async def _click_target(args: dict[str, Any]) -> dict[str, Any]:
            res = await svc.click_target(
                target=str(args["target"]),
                action=ActionType(str(args.get("action", "click")).lower()),
                mode=PerceptionMode(str(args.get("mode", "auto")).lower()),
            )
            return res.model_dump(mode="json")

        async def _type_into(args: dict[str, Any]) -> dict[str, Any]:
            res = await svc.type_into(
                text=str(args["text"]),
                target=args.get("target"),
                press_enter=bool(args.get("press_enter", False)),
                clear_first=bool(args.get("clear_first", False)),
                mode=PerceptionMode(str(args.get("mode", "auto")).lower()),
            )
            return res.model_dump(mode="json")

        async def _perform_action(args: dict[str, Any]) -> dict[str, Any]:
            req = ActionRequest(
                action=ActionType(str(args["action"]).lower()),
                element_id=args.get("element_id"),
                x=args.get("x"),
                y=args.get("y"),
                to_x=args.get("to_x"),
                to_y=args.get("to_y"),
                text=args.get("text"),
                keys=list(args.get("keys") or []),
                delta_y=int(args.get("delta_y", 0)),
                preview_overlay=bool(args.get("preview_overlay", True)),
                target=args.get("target"),
            )
            res = await svc.execute_action(req)
            return res.model_dump(mode="json")

        async def _clipboard_action(args: dict[str, Any]) -> dict[str, Any]:
            return await svc.clipboard_action(
                action=str(args.get("action", "read")),
                text=args.get("text"),
            )

        async def _guide_user(args: dict[str, Any]) -> dict[str, Any]:
            ann = await svc.show_overlay(
                label=str(args.get("label", "Target")),
                element_id=args.get("element_id"),
                x=args.get("x"),
                y=args.get("y"),
                width=int(args.get("width", 0)),
                height=int(args.get("height", 0)),
                style=str(args.get("style", "box")),
                duration_ms=int(args.get("duration_ms", 5000)),
                target=args.get("target"),
            )
            return {"shown": True, "annotation": ann.model_dump(mode="json")}

        async def _annotate_screen(args: dict[str, Any]) -> dict[str, Any]:
            return await svc.annotate_screen(
                items=list(args.get("items") or []),
                coord_space=str(args.get("coord_space", "pixel")),
                clear_existing=bool(args.get("clear_existing", False)),
            )

        async def _clear_overlay(args: dict[str, Any]) -> dict[str, Any]:
            ann_id = args.get("annotation_id")
            await svc.clear_overlay(annotation_id=ann_id)
            return {"cleared": True, "annotation_id": ann_id}

        async def _inspect_region(args: dict[str, Any]) -> dict[str, Any]:
            bbox = BBox(
                x=int(args["x"]),
                y=int(args["y"]),
                width=max(8, int(args["width"])),
                height=max(8, int(args["height"])),
            )
            prompt = str(
                args.get(
                    "prompt",
                    "Read all text and describe UI elements visible in this screen region.",
                )
            )
            return await svc.inspect_region(bbox=bbox, prompt=prompt)

        async def _describe_screen(args: dict[str, Any]) -> dict[str, Any]:
            prompt = str(
                args.get(
                    "prompt",
                    "Describe what is currently visible on the user's screen, including web page content, video titles, text, and interactive controls.",
                )
            )
            return await svc.describe_screen(prompt=prompt)

        async def _get_safety_status(_args: dict[str, Any]) -> dict[str, Any]:
            return svc.safety.snapshot()

        return [
            ToolSpec(
                name="get_screen_state",
                description="Inspect the active window UI tree, OCR text, and screen diff without raw video.",
                parameters={
                    "type": "object",
                    "properties": {
                        "mode": {"type": "string", "enum": ["auto", "tree", "vision", "compare"]},
                        "query": {"type": "string"},
                        "max_elements": {"type": "integer"},
                        "include_diff": {"type": "boolean"},
                    },
                },
                handler=_get_screen_state,
            ),
            ToolSpec(
                name="find_element",
                description="Locate a specific UI element by label or description using OS tree, OCR, and local VLM fallback.",
                parameters={
                    "type": "object",
                    "properties": {
                        "target": {"type": "string"},
                        "mode": {"type": "string", "enum": ["auto", "tree", "vision"]},
                    },
                    "required": ["target"],
                },
                handler=_find_element,
            ),
            ToolSpec(
                name="list_windows",
                description="List all open visible desktop windows (title, app name, active/minimized/maximized state, bounds).",
                parameters={"type": "object", "properties": {}},
                handler=_list_windows,
            ),
            ToolSpec(
                name="control_window",
                description="Minimize, maximize, restore, focus, snap left/right, or close a desktop window.",
                parameters={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["minimize", "maximize", "restore", "focus", "close", "snap_left", "snap_right"],
                        },
                        "target": {"type": "string"},
                    },
                    "required": ["action"],
                },
                handler=_control_window,
            ),
            ToolSpec(
                name="launch_or_open",
                description="Launch an application, open a website URL, or open a local file/folder.",
                parameters={
                    "type": "object",
                    "properties": {
                        "target": {"type": "string"},
                        "kind": {"type": "string", "enum": ["auto", "app", "url", "path"]},
                    },
                    "required": ["target"],
                },
                handler=_launch_or_open,
            ),
            ToolSpec(
                name="click_target",
                description="Find a UI element by visible label or description and click it in one verified step.",
                parameters={
                    "type": "object",
                    "properties": {
                        "target": {"type": "string"},
                        "action": {"type": "string", "enum": ["click", "double_click", "right_click"]},
                        "mode": {"type": "string", "enum": ["auto", "tree", "vision"]},
                    },
                    "required": ["target"],
                },
                handler=_click_target,
            ),
            ToolSpec(
                name="type_into",
                description="Type Unicode text into the focused control or click a named input field first.",
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "target": {"type": "string"},
                        "press_enter": {"type": "boolean"},
                        "clear_first": {"type": "boolean"},
                        "mode": {"type": "string", "enum": ["auto", "tree", "vision"]},
                    },
                    "required": ["text"],
                },
                handler=_type_into,
            ),
            ToolSpec(
                name="perform_action",
                description="Execute a low-level OS input action (click, drag, type, hotkey, scroll, media keys).",
                parameters={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["click", "double_click", "right_click", "move", "drag", "type", "hotkey", "scroll"],
                        },
                        "element_id": {"type": "string"},
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                        "to_x": {"type": "integer"},
                        "to_y": {"type": "integer"},
                        "text": {"type": "string"},
                        "keys": {"type": "array", "items": {"type": "string"}},
                        "delta_y": {"type": "integer"},
                        "preview_overlay": {"type": "boolean"},
                        "target": {"type": "string"},
                    },
                    "required": ["action"],
                },
                handler=_perform_action,
            ),
            ToolSpec(
                name="clipboard_action",
                description="Read from or write text to the system clipboard.",
                parameters={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["read", "write"]},
                        "text": {"type": "string"},
                    },
                },
                handler=_clipboard_action,
            ),
            ToolSpec(
                name="guide_user",
                description="Draw a visual highlight/arrow/circle with label on screen. Prefer passing target='<exact visible text/element>'.",
                parameters={
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "target": {"type": "string"},
                        "element_id": {"type": "string"},
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                        "width": {"type": "integer"},
                        "height": {"type": "integer"},
                        "style": {"type": "string"},
                        "duration_ms": {"type": "integer"},
                    },
                    "required": ["label"],
                },
                handler=_guide_user,
            ),
            ToolSpec(
                name="annotate_screen",
                description="Draw visual annotations (circles, highlights, arrows, freehand lines, spotlights, or floating glass notes) directly on screen.",
                parameters={
                    "type": "object",
                    "properties": {
                        "items": {"type": "array", "items": {"type": "object"}},
                        "coord_space": {"type": "string", "enum": ["pixel", "norm1000"]},
                        "clear_existing": {"type": "boolean"},
                    },
                    "required": ["items"],
                },
                handler=_annotate_screen,
            ),
            ToolSpec(
                name="clear_overlay",
                description="Clear active DeskPilot visual overlays from the user's screen.",
                parameters={
                    "type": "object",
                    "properties": {"annotation_id": {"type": "string"}},
                },
                handler=_clear_overlay,
            ),
            ToolSpec(
                name="inspect_region",
                description="Capture a specific screen rectangle and ask the local VLM to read text or explain details.",
                parameters={
                    "type": "object",
                    "properties": {
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                        "width": {"type": "integer"},
                        "height": {"type": "integer"},
                        "prompt": {"type": "string"},
                    },
                    "required": ["x", "y", "width", "height"],
                },
                handler=_inspect_region,
            ),
            ToolSpec(
                name="describe_screen",
                description="Capture the active window and ask the local VLM to read/describe visual content (web pages, videos, articles).",
                parameters={
                    "type": "object",
                    "properties": {"prompt": {"type": "string"}},
                },
                handler=_describe_screen,
            ),
            ToolSpec(
                name="get_safety_status",
                description="Inspect Safety Mode (guide vs act), kill-switch status, and active blacklist rules.",
                parameters={"type": "object", "properties": {}},
                handler=_get_safety_status,
            ),
        ]
