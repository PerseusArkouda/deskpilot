from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from deskpilot_core.models import PerceptionMode, SafetyMode


class VLMConfig(BaseModel):
    """Runtime-agnostic OpenAI-compatible Vision-Language Model settings (optional)."""

    enabled: bool = True
    provider_preset: str = "lmstudio"
    base_url: str = "http://localhost:1234/v1"
    model: str = "qwen3-vl-8b-instruct"
    api_key: str = ""
    timeout_s: float = 20.0
    max_image_dim: int = 1600
    grounding_template: str = "qwen3_vl"
    custom_system_prompt: str = ""
    custom_user_prompt: str = ""
    temperature: float = 0.0
    max_tokens: int = 1024


class PerceptionConfig(BaseModel):
    """Two-tier perception pipeline thresholds and heuristics."""

    default_mode: PerceptionMode = PerceptionMode.AUTO
    ocr_enabled: bool = True
    ocr_language: str = "auto"
    min_tree_elements: int = 3
    max_tree_elements: int = 80
    max_tree_depth: int = 8
    tree_timeout_ms: int = 650
    fallback_on_query_miss: bool = True
    fallback_window_classes: list[str] = Field(
        default_factory=lambda: [
            "Chrome_RenderWidgetHostHWND_Canvas",
            "SDL_app",
            "UnityWndClass",
            "UnrealWindow",
            "TscShellContainerClass",
            "RAIL_WINDOW",
        ]
    )


class SafetyConfig(BaseModel):
    """Execution mode, window/app blacklists, and kill-switch configuration."""

    mode: SafetyMode = SafetyMode.GUIDE
    blacklist_apps: list[str] = Field(
        default_factory=lambda: [
            "1password",
            "bitwarden",
            "keepass",
            "keepassxc",
            "lastpass",
            "dashlane",
            "keychain",
            "credentialui",
        ]
    )
    blacklist_title_patterns: list[str] = Field(
        default_factory=lambda: [
            r"(?i)password",
            r"(?i)1password",
            r"(?i)bitwarden",
            r"(?i)bank(ing)?",
            r"(?i)private browsing",
            r"(?i)incognito",
            r"(?i)wallet|seed phrase",
        ]
    )
    double_esc_window_ms: int = 450
    mouse_override_px: int = 120
    preview_before_act_ms: int = 250
    require_verification: bool = True
    protected_apps: list[str] = Field(
        default_factory=lambda: ["firefox", "chrome", "msedge", "brave"]
    )
    block_close_protected_apps: bool = True
    block_destructive_hotkeys: bool = True
    custom_safety_rules: str = ""


class OverlayConfig(BaseModel):
    """Click-through transparent screen overlay configuration."""

    enabled: bool = True
    backend: Literal["auto", "qt", "tk"] = "auto"
    default_duration_ms: int = 4500
    tree_color: str = "#10b981"
    vlm_color: str = "#f59e0b"
    act_color: str = "#38bdf8"


class CompanionConfig(BaseModel):
    """Always-visible subtle ambient desktop companion ('pet') settings."""

    enabled: bool = True
    corner: Literal["bottom-right", "bottom-left", "top-right", "top-left"] = "bottom-right"
    size: int = 54
    opacity: float = 0.92
    show_status_bubble: bool = True
    label: str = "DeskPilot"
    theme: Literal["cyan", "violet", "emerald", "amber", "rose"] = "cyan"
    avatar_path: str = ""
    show_ghost_cursor: bool = True
    show_keycap_hud: bool = True


class DaemonConfig(BaseModel):
    """HTTP / WebSocket / Streamable MCP server settings."""

    host: str = "127.0.0.1"
    port: int = 8765
    auth_token: str = ""
    allowed_hosts: list[str] = Field(default_factory=list)
    mcp_stateless: bool = True


class VoiceConfig(BaseModel):
    """Pluggable voice companion configuration (Gemini Live, Subscription CLI Bridge, Local LLM)."""

    enabled: bool = False
    backend: Literal["gemini_live", "subscription_cli", "local_llm"] = "gemini_live"
    brain_delegation: Literal["direct", "subscription_cli"] = "direct"
    activation_mode: Literal["push_to_talk", "toggle", "continuous"] = "push_to_talk"
    ptt_hotkey: str = "alt+space"
    input_device: str = "default"
    output_device: str = "default"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-live"
    gemini_voice: str = "Puck"
    cli_provider: Literal["agy", "claude", "codex", "custom"] = "agy"
    cli_model: str = ""
    cli_reasoning_effort: Literal["low", "medium", "high"] = "low"
    text_only: bool = False
    cli_custom_command: str = ""

    @field_validator("cli_provider", mode="before")
    @classmethod
    def _migrate_legacy_cli_provider(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() == "gemini":
            return "agy"
        return value
    cli_timeout_s: float = 45.0
    local_llm_base_url: str = ""
    local_llm_model: str = ""
    local_llm_api_key: str = ""
    stt_engine: Literal["auto", "faster_whisper", "openai_compatible"] = "auto"
    stt_model: str = "base"
    stt_language: str = "auto"
    stt_endpoint: str = ""
    stt_api_key: str = ""
    tts_engine: Literal["auto", "edge_neural", "openai_compatible", "os_native", "none"] = "auto"
    tts_voice: str = ""
    tts_endpoint: str = ""
    tts_api_key: str = ""
    barge_in: bool = True
    auto_sleep_seconds: int = 30
    system_prompt: str = ""


class DeskPilotConfig(BaseModel):
    """Root DeskPilot configuration."""

    vlm: VLMConfig = Field(default_factory=VLMConfig)
    perception: PerceptionConfig = Field(default_factory=PerceptionConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    overlay: OverlayConfig = Field(default_factory=OverlayConfig)
    companion: CompanionConfig = Field(default_factory=CompanionConfig)
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)


def default_data_dir() -> Path:
    """Return DeskPilot's persistent data directory."""
    env_dir = os.environ.get("DESKPILOT_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return Path.home() / ".deskpilot"


def default_config_path() -> Path:
    """Return path to config.json, respecting DESKPILOT_CONFIG."""
    env_path = os.environ.get("DESKPILOT_CONFIG")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return default_data_dir() / "config.json"


class ConfigStore:
    """Thread-safe JSON config persistence with atomic writes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_config_path()

    def load(self) -> DeskPilotConfig:
        if not self.path.exists():
            cfg = DeskPilotConfig()
            return cfg
        try:
            raw = self.path.read_text(encoding="utf-8")
            return DeskPilotConfig.model_validate_json(raw)
        except Exception:
            return DeskPilotConfig()

    def save(self, config: DeskPilotConfig) -> DeskPilotConfig:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(config.model_dump(mode="json"), indent=2)
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(payload, encoding="utf-8")
        tmp_path.replace(self.path)
        return config
