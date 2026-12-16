from __future__ import annotations
import json

from typing import Any, Protocol

from mcp.server.mcpserver import MCPServer
from mcp.types import ImageContent, TextContent

from deskpilot_core.models import (
    ActionRequest,
    ActionType,
    BBox,
    PerceptionMode,
    WindowActionRequest,
    WindowActionType,
)
from deskpilot_perception.service import DeskPilotService


class MCPBackend(Protocol):
    async def get_screen_state(
        self,
        mode: PerceptionMode = PerceptionMode.AUTO,
        query: str | None = None,
        max_elements: int = 70,
        include_diff: bool = True,
    ) -> dict[str, Any]: ...

    async def find_element(
        self, target: str, mode: PerceptionMode = PerceptionMode.AUTO
    ) -> dict[str, Any]: ...

    async def guide_user(
        self,
        label: str,
        element_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int = 0,
        height: int = 0,
        style: str = "box",
        duration_ms: int = 5000,
        target: str | None = None,
    ) -> dict[str, Any]: ...

    async def annotate_screen(
        self,
        items: list[dict[str, Any]],
        coord_space: str = "pixel",
        clear_existing: bool = False,
    ) -> dict[str, Any]: ...

    async def clear_overlay(self, annotation_id: str | None = None) -> dict[str, Any]: ...

    async def perform_action(self, request: ActionRequest) -> dict[str, Any]: ...

    async def click_target(
        self,
        target: str,
        action: ActionType = ActionType.CLICK,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> dict[str, Any]: ...

    async def type_into(
        self,
        text: str,
        target: str | None = None,
        press_enter: bool = False,
        clear_first: bool = False,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> dict[str, Any]: ...

    async def list_windows(self) -> dict[str, Any]: ...

    async def control_window(self, request: WindowActionRequest) -> dict[str, Any]: ...

    async def launch_or_open(self, target: str, kind: str = "auto") -> dict[str, Any]: ...

    async def clipboard_action(
        self, action: str = "read", text: str | None = None
    ) -> dict[str, Any]: ...

    async def inspect_region(self, bbox: BBox, prompt: str) -> dict[str, Any]: ...

    async def visual_step(self, goal: str, execute: bool = True) -> dict[str, Any]: ...

    async def describe_screen(self, prompt: str) -> dict[str, Any]: ...

    async def get_safety_status(self) -> dict[str, Any]: ...


class ServiceMCPBackend:
    """Adapts an in-process DeskPilotService directly to the MCP backend interface."""

    def __init__(self, service: DeskPilotService) -> None:
        self._service = service

    async def get_screen_state(
        self,
        mode: PerceptionMode = PerceptionMode.AUTO,
        query: str | None = None,
        max_elements: int = 70,
        include_diff: bool = True,
    ) -> dict[str, Any]:
        res = await self._service.inspect_screen(
            mode=mode,
            query=query,
            max_elements=max_elements,
            include_diff=include_diff,
            include_screenshot=False,
        )
        return res.to_compact_mcp_dict()

    async def find_element(
        self, target: str, mode: PerceptionMode = PerceptionMode.AUTO
    ) -> dict[str, Any]:
        el, res = await self._service.find_element(target=target, mode=mode)
        return {
            "found": el is not None,
            "element": el.to_compact_dict() if el else None,
            "window": res.window.title,
            "mode_used": res.mode_used.value,
            "fallback_triggered": res.fallback_triggered,
            "timings_ms": res.timings.model_dump(mode="json"),
        }

    async def guide_user(
        self,
        label: str,
        element_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int = 0,
        height: int = 0,
        style: str = "box",
        duration_ms: int = 5000,
        target: str | None = None,
    ) -> dict[str, Any]:
        ann = await self._service.show_overlay(
            label=label,
            element_id=element_id,
            x=x,
            y=y,
            width=width,
            height=height,
            style=style,
            duration_ms=duration_ms,
            target=target,
        )
        return {"shown": True, "annotation": ann.model_dump(mode="json")}

    async def annotate_screen(
        self,
        items: list[dict[str, Any]],
        coord_space: str = "pixel",
        clear_existing: bool = False,
    ) -> dict[str, Any]:
        return await self._service.annotate_screen(
            items=items,
            coord_space=coord_space,
            clear_existing=clear_existing,
        )

    async def clear_overlay(self, annotation_id: str | None = None) -> dict[str, Any]:
        await self._service.clear_overlay(annotation_id=annotation_id)
        return {"cleared": True, "annotation_id": annotation_id}

    async def perform_action(self, request: ActionRequest) -> dict[str, Any]:
        res = await self._service.execute_action(request)
        return res.model_dump(mode="json")

    async def click_target(
        self,
        target: str,
        action: ActionType = ActionType.CLICK,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> dict[str, Any]:
        res = await self._service.click_target(target=target, action=action, mode=mode)
        return res.model_dump(mode="json")

    async def type_into(
        self,
        text: str,
        target: str | None = None,
        press_enter: bool = False,
        clear_first: bool = False,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> dict[str, Any]:
        res = await self._service.type_into(
            text=text,
            target=target,
            press_enter=press_enter,
            clear_first=clear_first,
            mode=mode,
        )
        return res.model_dump(mode="json")

    async def list_windows(self) -> dict[str, Any]:
        wins = await self._service.list_windows()
        return {"windows": [w.model_dump(mode="json") for w in wins]}

    async def control_window(self, request: WindowActionRequest) -> dict[str, Any]:
        res = await self._service.control_window(request)
        return res.model_dump(mode="json")

    async def launch_or_open(self, target: str, kind: str = "auto") -> dict[str, Any]:
        return await self._service.launch_or_open(target=target, kind=kind)

    async def clipboard_action(
        self, action: str = "read", text: str | None = None
    ) -> dict[str, Any]:
        return await self._service.clipboard_action(action=action, text=text)

    async def inspect_region(self, bbox: BBox, prompt: str) -> dict[str, Any]:
        return await self._service.inspect_region(bbox=bbox, prompt=prompt)

    async def visual_step(self, goal: str, execute: bool = True) -> dict[str, Any]:
        return await self._service.visual_step(goal=goal, execute=execute)

    async def describe_screen(self, prompt: str) -> dict[str, Any]:
        return await self._service.describe_screen(prompt=prompt)

    async def get_safety_status(self) -> dict[str, Any]:
        return self._service.safety.snapshot()


def create_mcp_server(backend: MCPBackend | DeskPilotService) -> MCPServer:
    """Create the DeskPilot MCPServer with full computer-use tools optimized for voice & chat agents."""
    resolved_backend: MCPBackend = (
        ServiceMCPBackend(backend) if isinstance(backend, DeskPilotService) else backend
    )

    mcp = MCPServer(
        name="deskpilot",
        instructions=(
            "DeskPilot gives you direct local desktop perception, screen overlays, window management, "
            "app/URL launching, and OS mouse/keyboard control. Call the action tool directly when the user asks "
            "you to act (do NOT pre-check get_safety_status first; DeskPilot enforces Guide/Act mode, blacklists, "
            "and kill-switch locally and returns a clear status if blocked). Use describe_screen when the user asks "
            "to read visual content, web pages, articles, or YouTube video titles on screen; use control_window "
            "for minimizing/maximizing/focusing/snapping/closing windows; launch_or_open for apps/URLs/files; "
            "click_target and type_into for 1-step semantic UI actions (ALWAYS keep mode='auto' by default  it inspects "
            "the deterministic OS UI tree including all visible browser tabs + local OCR before VLM fallback, whereas mode='vision' "
            "skips the UI tree and struggles with small browser tabs; prefer click_target(target='<exact label or tab title>') "
            "over blind ctrl+tab cycling or guessing tab indices  to switch to an open browser tab call "
            "click_target(target='<site or tab title>', mode='auto'), and if many tabs are open and one is scrolled out of view click 'Search and manage tabs'; "
            "use type_into whenever the user wants text entered into a chat prompt, editor, or input field  NOT annotate_screen); and get_screen_state, guide_user, or "
            "annotate_screen to highlight, circle, point with arrows, draw freehand, or place floating visual overlay cards. "
            "MOUSE-FIRST POLICY: Prefer mouse interactions (click_target, perform_action move/click/drag/scroll) and control_window over keyboard shortcuts so actions remain reliable across Windows, macOS, and Linux regardless of focus. Reserve keyboard input for typing text (type_into) or when the user explicitly requests a key/shortcut. "
            "If click_target returns status='offscreen', click the app's tab/search button (e.g. 'Search and manage tabs'), type a short keyword with type_into(text='...', press_enter=False) (omit target when the search box auto-focuses), and click 'Switch to Tab' or the matching item from 'Revealed controls' (only use down+enter if no clickable item is exposed). Always verify post_window_title changed before proceeding to the next step. "
            "Always inspect 'Revealed controls' in action responses (newly appeared sliders, menus, or popups) to complete multi-step adjustments immediately. "
            "Video/media players and modern web apps auto-hide controls (volume sliders, timelines, hover toolbars) until hovered: "
            "hover the player or Mute/Speaker button first (e.g. perform_action(action='move', target='Mute') or move over the lower-left player bar) to reveal the hidden player controls, then call find_element(target='volume slider', mode='vision') (or click_target with mode='vision') to get exact coordinates for click/drag (do NOT use inspect_region to locate clickable controls since it returns no coordinates) and NEVER send OS media keys like media_play_pause (which trigger background tabs) or player keyboard shortcuts. "
            "CRITICAL FOR VISUAL ACCURACY: When highlighting, circling, pointing at, or placing a floating note beside something on screen, "
            "ALWAYS pass target='<exact visible text or UI element description>' (or element_id from get_screen_state) instead of guessing x/y coordinates."
        ),
    )

    @mcp.tool()
    async def get_screen_state(
        mode: str = "auto",
        query: str | None = None,
        max_elements: int = 70,
        include_diff: bool = True,
    ) -> dict[str, Any]:
        """Inspect the active window UI tree and screen diff without sending raw video.

        Args:
            mode: 'auto' (OS tree first, local VLM fallback if sparse/missing), 'tree', 'vision', or 'compare'.
            query: Optional UI element label to search for.
            max_elements: Maximum compact elements to return (default 70).
            include_diff: Include fast in-memory screen diff status.
        """
        return await resolved_backend.get_screen_state(
            mode=PerceptionMode(mode.lower()),
            query=query,
            max_elements=max_elements,
            include_diff=include_diff,
        )

    @mcp.tool()
    async def find_element(target: str, mode: str = "auto") -> dict[str, Any]:
        """Locate a specific UI element (including browser tabs, toolbar buttons, links, or text) by name or description. Prefer mode='auto' (OS tree + OCR then VLM fallback) over 'vision' for small tabs and text controls."""
        return await resolved_backend.find_element(
            target=target, mode=PerceptionMode(mode.lower())
        )

    @mcp.tool()
    async def list_windows() -> dict[str, Any]:
        """List all open visible desktop windows (title, app name, active/minimized/maximized state, bounds)."""
        return await resolved_backend.list_windows()

    @mcp.tool()
    async def control_window(action: str, target: str | None = None, confirmed: bool = False) -> dict[str, Any]:
        """Control an application window directly without needing click coordinates.

        Args:
            action: 'minimize', 'maximize', 'restore', 'focus', 'close', 'snap_left', or 'snap_right'.
            target: Optional window title or app name (e.g. 'firefox', 'notepad', 'vscode'). Omit to target the active window.
            confirmed: Set to True ONLY after the user explicitly confirms closing a protected app.
        """
        req = WindowActionRequest(action=WindowActionType(action.lower()), target=target, confirmed=confirmed)
        return await resolved_backend.control_window(req)

    @mcp.tool()
    async def launch_or_open(target: str, kind: str = "auto") -> dict[str, Any]:
        """Launch an application, open a website URL, or open a local file/folder.

        Args:
            target: App name (e.g. 'notepad', 'calculator', 'chrome', 'firefox', 'vscode', 'spotify', 'terminal', 'settings'), URL (e.g. 'https://youtube.com'), or local path.
            kind: 'auto', 'app', 'url', or 'path'.
        """
        return await resolved_backend.launch_or_open(target=target, kind=kind)

    @mcp.tool()
    async def click_target(
        target: str, action: str = "click", mode: str = "auto"
    ) -> dict[str, Any]:
        """Find a UI element by exact visible label or specific description and click it in one verified step.

        Args:
            target: Exact visible text, browser tab title, video title, or specific UI label (e.g. 'YouTube', 'Search and manage tabs', 'How I Built an ESP32 Voice Assistant', 'Save'). To switch to an open tab, pass the site/tab title with mode='auto' (or click 'Search and manage tabs' if off-screen). Avoid vague generic phrases like 'the video' when multiple items exist.
            action: 'click', 'double_click', or 'right_click'.
            mode: 'auto' (recommended default: OS tree + OCR then VLM fallback), 'tree', or 'vision'. Avoid 'vision' for browser tabs or text controls.
        """
        return await resolved_backend.click_target(
            target=target,
            action=ActionType({'key': 'hotkey', 'keypress': 'hotkey', 'press': 'hotkey', 'shortcut': 'hotkey', 'hover': 'move'}.get(action.strip().lower(), action.strip().lower())),
            mode=PerceptionMode(mode.lower()),
        )

    @mcp.tool()
    async def type_into(
        text: str,
        target: str | None = None,
        press_enter: bool = False,
        clear_first: bool = False,
        mode: str = "auto",
    ) -> dict[str, Any]:
        """Type Unicode text into the focused control or click a named input field first.

        Args:
            text: Exact text to type (supports full Unicode/Greek/English).
            target: Optional field/input label to locate and click before typing.
            press_enter: Press Enter right after typing.
            clear_first: Select all and clear existing text before typing.
            mode: 'auto', 'tree', or 'vision'.
        """
        return await resolved_backend.type_into(
            text=text,
            target=target,
            press_enter=press_enter,
            clear_first=clear_first,
            mode=PerceptionMode(mode.lower()),
        )

    @mcp.tool()
    async def perform_action(
        action: str,
        element_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        to_x: int | None = None,
        to_y: int | None = None,
        text: str | None = None,
        keys: list[str] | None = None,
        delta_y: int = 0,
        preview_overlay: bool = True,
        target: str | None = None,
    ) -> dict[str, Any]:
        """Execute a low-level verified OS input action directly. Call this immediately when needed.

        Args:
            action: 'click', 'double_click', 'right_click', 'move', 'drag', 'type', 'hotkey', or 'scroll'.
            element_id: Target element ID from get_screen_state (e.g. 'e3' or 'v1').
            x: Physical screen X coordinate.
            y: Physical screen Y coordinate.
            to_x: Destination X coordinate when action='drag'.
            to_y: Destination Y coordinate when action='drag'.
            text: Text to type when action='type'.
            keys: Key names for action='hotkey' (e.g. ['down'], ['enter'], ['esc']).
            delta_y: Scroll wheel steps when action='scroll' (negative scrolls down).
            preview_overlay: Briefly highlight target on screen before acting.
            target: Visible label/description to resolve to coordinates when no element_id/x/y is given (e.g. to hover a player).
        """
        req = ActionRequest(
            action=ActionType(action.lower()),
            element_id=element_id,
            x=x,
            y=y,
            to_x=to_x,
            to_y=to_y,
            text=text,
            keys=keys or [],
            delta_y=delta_y,
            preview_overlay=preview_overlay,
            target=target,
        )
        return await resolved_backend.perform_action(req)

    @mcp.tool()
    async def clipboard_action(action: str = "read", text: str | None = None) -> dict[str, Any]:
        """Read from or write to the system clipboard (respects active window blacklist and Act mode)."""
        return await resolved_backend.clipboard_action(action=action, text=text)

    @mcp.tool()
    async def guide_user(
        label: str,
        element_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int = 0,
        height: int = 0,
        style: str = "box",
        duration_ms: int = 5000,
        target: str | None = None,
    ) -> dict[str, Any]:
        """Draw a transparent click-through highlight/arrow and label on screen. Prefer passing target='<visible text/element>' or element_id over guessing x/y."""
        return await resolved_backend.guide_user(
            label=label,
            element_id=element_id,
            x=x,
            y=y,
            width=width,
            height=height,
            style=style,
            duration_ms=duration_ms,
            target=target,
        )

    @mcp.tool()
    async def annotate_screen(
        items: list[dict[str, Any]],
        coord_space: str = "pixel",
        clear_existing: bool = False,
    ) -> dict[str, Any]:
        """Draw visual annotations (circles, highlights, arrows, freehand lines, spotlights, or floating glass notes) directly on screen.
        NEVER guess x/y coordinates when pointing to visible UI or text — pass target='<exact text or element>' (or element_id) on each item so DeskPilot grounds the exact bounding box automatically.
        Use type_into (NOT annotate_screen) when the user wants text typed/submitted into an application prompt or input field.

        Args:
            items: List of drawing dicts. Supported keys per item:
                - target: Recommended semantic description or exact visible text to ground automatically via UI tree + local VLM (e.g. 'the yellow warning banner', 'Pause button', 'the paragraph starting with All good').
                - mode: Optional grounding mode ('auto', 'vision', or 'tree') when using target.
                - style: 'box', 'circle', 'highlight', 'arrow', 'line', 'freehand', 'text', 'note', 'spotlight', 'pulse', or 'dot'.
                - element_id: Optional cached ID from get_screen_state.
                - x, y, width, height: Optional explicit coordinates (only when target/element_id are not applicable).
                - arrow_from: [x, y] optional tail origin for style='arrow'.
                - points: [[x, y], ...] polyline coordinates for style='line' or 'freehand'.
                - title, label: Floating card title and body/label text (Unicode supported). For anchored 'note', the card is placed beside the grounded target with a leader line.
                - color: Optional hex color (e.g. '#22d3ee', '#fbbf24', '#10b981').
                - duration_ms: Auto-fade duration in ms (0 = stay until clear_overlay).
            coord_space: 'pixel' (physical screen pixels) or 'norm1000' (0-1000 normalized coordinates).
            clear_existing: Clear previous drawings before rendering this batch.
        """
        return await resolved_backend.annotate_screen(
            items=items,
            coord_space=coord_space,
            clear_existing=clear_existing,
        )

    @mcp.tool()
    async def clear_overlay(annotation_id: str | None = None) -> dict[str, Any]:
        """Clear all active DeskPilot visual overlays (or a single annotation by ID) from the user's screen."""
        return await resolved_backend.clear_overlay(annotation_id=annotation_id)

    _vlm_enabled = False
    try:
        if isinstance(backend, DeskPilotService):
            _vlm_enabled = bool(backend.config.vlm.enabled)
        else:
            from deskpilot_core.config import load_config
            _vlm_enabled = bool(load_config().vlm.enabled)
    except Exception:
        _vlm_enabled = False

    if _vlm_enabled:
        @mcp.tool()
        async def inspect_region(
            x: int,
            y: int,
            width: int,
            height: int,
            prompt: str = "Read all text and describe UI elements visible in this screen region.",
        ) -> dict[str, Any]:
            """Capture a specific screen rectangle and ask the local VLM to read text or explain visual details."""
            bbox = BBox(x=x, y=y, width=max(8, width), height=max(8, height))
            return await resolved_backend.inspect_region(bbox=bbox, prompt=prompt)

        @mcp.tool()
        async def visual_step(goal: str, execute: bool = True) -> dict[str, Any]:
            """Use the local VLM (e.g. Qwen3-VL) to inspect the current screen, plan exact 0..1000 coordinates for a visual goal (games, canvases, sliders, custom UI), execute the action(s), and return clean JSON."""
            return await resolved_backend.visual_step(goal=goal, execute=execute)

        @mcp.tool()
        async def describe_screen(
            prompt: str = "Describe what is currently visible on the user's screen, including web page content, video titles, text, and interactive controls.",
        ) -> dict[str, Any]:
            """Capture the active window and ask the local VLM to read/describe its visual content (web pages, YouTube videos, articles, images), also listing open visible browser tabs on browser windows."""
            return await resolved_backend.describe_screen(prompt=prompt)

    @mcp.tool()
    async def capture_screenshot(max_width: int = 1280, quality: int = 75) -> list[TextContent | ImageContent]:
        """Capture the current desktop screen and return it directly as an image for multimodal LLMs (no local VLM required)."""
        import base64
        import io
        import time
        from PIL import Image
        t0 = time.perf_counter()

        img = None
        try:
            import mss
            with mss.mss() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                raw = sct.grab(mon)
                img = Image.frombytes("RGB", raw.size, raw.rgb)
        except Exception:
            from PIL import ImageGrab
            img = ImageGrab.grab().convert("RGB")

        orig_w, orig_h = img.size
        if max_width > 0 and orig_w > max_width:
            new_h = max(1, int(orig_h * (max_width / orig_w)))
            img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=max(30, min(95, quality)))
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        svc = backend if isinstance(backend, DeskPilotService) else getattr(resolved_backend, "_service", None)
        if svc is not None and hasattr(svc, "_record_audit"):
            try:
                await svc._record_audit(
                    category="perception",
                    event="perception.screenshot",
                    status="ok",
                    summary=f"Captured screenshot {orig_w}x{orig_h} -> {img.width}x{img.height} in {elapsed_ms:.1f} ms",
                    duration_ms=round(elapsed_ms, 2),
                    details={"orig_width": orig_w, "orig_height": orig_h, "sent_width": img.width, "sent_height": img.height},
                )
            except Exception:
                pass

        return [
            TextContent(
                type="text",
                text=(
                    f"Screenshot captured. Real screen resolution: {orig_w}x{orig_h} pixels "
                    f"(image sent at {img.width}x{img.height}). "
                    f"When calling perform_action with pixel coordinates, map to 0..{orig_w} x 0..{orig_h}."
                ),
            ),
            ImageContent(type="image", data=b64, mimeType="image/jpeg"),
        ]

    @mcp.tool()
    async def get_safety_status() -> dict[str, Any]:
        """Inspect Safety Mode (guide vs act), kill-switch status, and active blacklist rules."""
        return await resolved_backend.get_safety_status()

    return mcp
