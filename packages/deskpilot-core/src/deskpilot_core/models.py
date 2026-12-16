from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class ElementSource(str, Enum):
    TREE = "tree"
    OCR = "ocr"
    VLM = "vlm"
    HYBRID = "hybrid"


class PerceptionMode(str, Enum):
    AUTO = "auto"
    TREE = "tree"
    VISION = "vision"
    COMPARE = "compare"


class SafetyMode(str, Enum):
    GUIDE = "guide"
    ACT = "act"


class CompanionMood(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    SCANNING = "scanning"
    THINKING = "thinking"
    SPEAKING = "speaking"
    GUIDING = "guiding"
    ACTING = "acting"
    BLOCKED = "blocked"
    KILLED = "killed"


class VoiceState(str, Enum):
    OFF = "off"
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"


class ActionType(str, Enum):
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    MOVE = "move"
    DRAG = "drag"
    TYPE = "type"
    HOTKEY = "hotkey"
    SCROLL = "scroll"


class WindowActionType(str, Enum):
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"
    RESTORE = "restore"
    FOCUS = "focus"
    CLOSE = "close"
    SNAP_LEFT = "snap_left"
    SNAP_RIGHT = "snap_right"


class BBox(BaseModel):
    """Axis-aligned screen bounding box in physical pixels."""

    x: int
    y: int
    width: int
    height: int

    @property
    def x2(self) -> int:
        return self.x + max(0, self.width)

    @property
    def y2(self) -> int:
        return self.y + max(0, self.height)

    @property
    def cx(self) -> int:
        return self.x + max(0, self.width) // 2

    @property
    def cy(self) -> int:
        return self.y + max(0, self.height) // 2

    @property
    def area(self) -> int:
        return max(0, self.width) * max(0, self.height)

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px <= self.x2 and self.y <= py <= self.y2

    def scale(self, sx: float, sy: float, origin_x: int = 0, origin_y: int = 0) -> BBox:
        return BBox(
            x=int(round(origin_x + self.x * sx)),
            y=int(round(origin_y + self.y * sy)),
            width=max(1, int(round(self.width * sx))),
            height=max(1, int(round(self.height * sy))),
        )


class UIElement(BaseModel):
    """Normalized representation of a UI control or grounded visual element."""

    id: str
    role: str
    name: str = ""
    bbox: BBox
    source: ElementSource = ElementSource.TREE
    value: str = ""
    enabled: bool = True
    focused: bool = False
    interactive: bool = True
    confidence: float = 1.0
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_compact_dict(self) -> dict[str, Any]:
        """Serialize to a token-efficient dictionary for LLM/MCP consumption."""
        data: dict[str, Any] = {
            "id": self.id,
            "role": self.role,
            "name": self.name,
            "bbox": [self.bbox.x, self.bbox.y, self.bbox.width, self.bbox.height],
            "center": [self.bbox.cx, self.bbox.cy],
            "source": self.source.value,
        }
        if self.value:
            data["value"] = self.value[:120]
        if not self.enabled:
            data["enabled"] = False
        if self.focused:
            data["focused"] = True
        if self.source != ElementSource.TREE:
            data["confidence"] = round(self.confidence, 3)
        return data


class WindowContext(BaseModel):
    """Metadata describing the active foreground window."""

    title: str = ""
    app_name: str = ""
    pid: int = 0
    hwnd: int = 0
    bbox: BBox | None = None
    class_name: str = ""
    is_blacklisted: bool = False
    blacklist_reason: str | None = None


_BROWSER_APP_NAMES: frozenset[str] = frozenset(
    {
        "firefox.exe",
        "chrome.exe",
        "msedge.exe",
        "brave.exe",
        "opera.exe",
        "vivaldi.exe",
        "arc.exe",
        "firefox",
        "google chrome",
        "microsoft edge",
        "safari",
        "brave browser",
        "chromium",
    }
)


def is_browser_tab_element(el: UIElement, window: WindowContext) -> bool:
    """Return True if a UIElement represents a top-level browser tab rather than in-page ARIA tabs."""
    if el.role != "TabItem" or not el.name.strip():
        return False
    if el.metadata.get("browser_tab"):
        return True
    if window.app_name.lower() not in _BROWSER_APP_NAMES:
        return False
    if window.bbox is None:
        return True
    return el.bbox.y <= window.bbox.y + 95


class WindowInfo(BaseModel):
    """Summary of an open desktop window."""

    hwnd: int = 0
    pid: int = 0
    title: str = ""
    app_name: str = ""
    class_name: str = ""
    bbox: BBox | None = None
    is_active: bool = False
    is_minimized: bool = False
    is_maximized: bool = False
    is_blacklisted: bool = False


class WindowActionRequest(BaseModel):
    """Requested native OS window operation."""

    action: WindowActionType
    target: str | None = None
    confirmed: bool = False


class WindowActionResult(BaseModel):
    """Outcome of a native window management operation."""

    ok: bool
    status: str  # executed | blocked | guide_only | killed | not_found | error
    message: str
    action: WindowActionType
    window: WindowInfo | None = None
    elapsed_ms: float = 0.0


class ScreenDiff(BaseModel):
    """Result of fast in-memory frame differencing."""

    changed: bool = True
    diff_ratio: float = 0.0
    dirty_regions: list[BBox] = Field(default_factory=list)
    compute_ms: float = 0.0
    screen_width: int = 0
    screen_height: int = 0


class PerceptionTimings(BaseModel):
    """Latency breakdown across perception stages."""

    tree_ms: float = 0.0
    ocr_ms: float = 0.0
    diff_ms: float = 0.0
    vlm_ms: float = 0.0
    total_ms: float = 0.0


class PerceptionResult(BaseModel):
    """Complete output from the hybrid perception pipeline."""

    window: WindowContext
    elements: list[UIElement] = Field(default_factory=list)
    vlm_elements: list[UIElement] = Field(default_factory=list)
    mode_requested: PerceptionMode = PerceptionMode.AUTO
    mode_used: PerceptionMode = PerceptionMode.TREE
    fallback_triggered: bool = False
    fallback_reason: str | None = None
    diff: ScreenDiff | None = None
    timings: PerceptionTimings = Field(default_factory=PerceptionTimings)
    screenshot_b64: str | None = None
    screenshot_width: int = 0
    screenshot_height: int = 0
    timestamp: datetime = Field(default_factory=utc_now)

    def to_compact_mcp_dict(self) -> dict[str, Any]:
        """Return a token-efficient summary payload for MCP callers."""
        browser_tabs = [
            {"id": el.id, "name": el.name.strip()[:60]}
            for el in self.elements
            if is_browser_tab_element(el, self.window)
        ]
        payload: dict[str, Any] = {
            "window": {
                "title": self.window.title,
                "app": self.window.app_name,
                "class": self.window.class_name,
                "blacklisted": self.window.is_blacklisted,
                "blacklist_reason": self.window.blacklist_reason,
                "bbox": (
                    [
                        self.window.bbox.x,
                        self.window.bbox.y,
                        self.window.bbox.width,
                        self.window.bbox.height,
                    ]
                    if self.window.bbox
                    else None
                ),
            },
        }
        if browser_tabs:
            payload["browser_tabs"] = browser_tabs
        payload.update(
            {
                "mode_used": self.mode_used.value,
                "fallback_triggered": self.fallback_triggered,
                "fallback_reason": self.fallback_reason,
                "diff": (
                    {
                        "changed": self.diff.changed,
                        "diff_ratio": round(self.diff.diff_ratio, 4),
                        "screen": [self.diff.screen_width, self.diff.screen_height],
                    }
                    if self.diff
                    else None
                ),
                "timings_ms": {
                    "tree": round(self.timings.tree_ms, 2),
                    "ocr": round(self.timings.ocr_ms, 2),
                    "diff": round(self.timings.diff_ms, 2),
                    "vlm": round(self.timings.vlm_ms, 2),
                    "total": round(self.timings.total_ms, 2),
                },
                "element_count": len(self.elements),
                "elements": [el.to_compact_dict() for el in self.elements],
            }
        )
        return payload


class OverlayAnnotation(BaseModel):
    """Visual overlay instruction drawn on the transparent screen layer."""

    id: str = Field(default_factory=lambda: f"ov_{uuid.uuid4().hex[:8]}")
    bbox: BBox | None = None
    point: tuple[int, int] | None = None
    label: str = ""
    title: str = ""
    style: str = "box"  # box | circle | highlight | arrow | line | freehand | text | note | spotlight | pulse | dot
    color: str = "#10b981"
    duration_ms: int = 4500
    arrow_from: tuple[int, int] | None = None
    points: list[tuple[int, int]] = Field(default_factory=list)
    opacity: float = 0.9
    stroke_width: int = 3
    font_size: int = 14


class GhostCursorEvent(BaseModel):
    """Real-time AI Ghost Cursor movement and click ripple event."""

    x: int
    y: int
    to_x: int | None = None
    to_y: int | None = None
    action: str = "move"
    label: str = ""
    delta_y: int = 0


class KeycapEvent(BaseModel):
    """Floating keycap / typing indicator HUD event."""

    keys: list[str] = Field(default_factory=list)
    text: str = ""
    duration_ms: int = 1500


class CompanionState(BaseModel):
    """Live state of the always-visible ambient desktop companion widget."""

    enabled: bool = True
    mood: CompanionMood = CompanionMood.IDLE
    status_text: str = "Ready"
    safety_mode: SafetyMode = SafetyMode.GUIDE
    killed: bool = False
    audio_level: float = 0.0


class VoiceTranscriptItem(BaseModel):
    """Single message or tool event emitted by the Voice Companion."""

    id: str = Field(default_factory=lambda: f"vt_{uuid.uuid4().hex[:8]}")
    role: str = "assistant"  # user | assistant | tool | system
    text: str
    timestamp: datetime = Field(default_factory=utc_now)
    backend: str = ""


class VoiceStatus(BaseModel):
    """Current live status snapshot of the Voice Companion subsystem."""

    enabled: bool = False
    running: bool = False
    state: VoiceState = VoiceState.OFF
    backend: str = "gemini_live"
    activation_mode: str = "push_to_talk"
    audio_level: float = 0.0
    ptt_active: bool = False
    error: str | None = None
    transcript: list[VoiceTranscriptItem] = Field(default_factory=list)


class ActionRequest(BaseModel):
    """Requested OS input action."""

    action: ActionType
    element_id: str | None = None
    x: int | None = None
    y: int | None = None
    to_x: int | None = None
    to_y: int | None = None
    text: str | None = None
    keys: list[str] = Field(default_factory=list)
    delta_y: int = 0
    preview_overlay: bool = True
    label: str = ""
    coord_space: str = "pixel"
    target: str | None = None


class ActionVerification(BaseModel):
    """Post-action screen/window change verification."""

    verified: bool = False
    changed: bool = False
    diff_ratio: float = 0.0
    region_diff_ratio: float = 0.0
    active_window_changed: bool = False
    pre_window_title: str = ""
    post_window_title: str = ""
    verify_ms: float = 0.0
    revealed_controls: list[dict[str, Any]] = Field(default_factory=list)


class ActionResult(BaseModel):
    """Outcome of an action execution attempt."""

    ok: bool
    status: str  # executed | blocked | guide_only | killed | error
    message: str
    action: ActionType
    target_x: int | None = None
    target_y: int | None = None
    window: WindowContext | None = None
    verification: ActionVerification | None = None
    elapsed_ms: float = 0.0


class AuditEntry(BaseModel):
    """Persistent audit log entry for perception, overlay, safety, and action events."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: datetime = Field(default_factory=utc_now)
    category: str  # perception | action | overlay | safety | vlm | system
    event: str
    status: str = "ok"  # ok | blocked | warning | error
    window_title: str = ""
    app_name: str = ""
    summary: str = ""
    duration_ms: float = 0.0
    details: dict[str, Any] = Field(default_factory=dict)


class PlatformCapabilities(BaseModel):
    """Declared capabilities of the active OS platform adapter."""

    platform_name: str
    os_display: str
    accessibility: bool = False
    ocr: bool = False
    screen_capture: bool = False
    input_injection: bool = False
    overlay: bool = False
    companion_widget: bool = False
    kill_switch: bool = False
    notes: str = ""


class VLMTestResult(BaseModel):
    """Diagnostics returned by VLM endpoint connectivity & model check."""

    ok: bool
    base_url: str
    model: str
    latency_ms: float = 0.0
    available_models: list[str] = Field(default_factory=list)
    model_found: bool = False
    error: str | None = None
