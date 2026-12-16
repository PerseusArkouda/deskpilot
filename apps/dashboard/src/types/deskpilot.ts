export type SafetyMode = "guide" | "act";
export type PerceptionMode = "auto" | "tree" | "vision" | "compare";
export type CompanionMood = "idle" | "listening" | "scanning" | "thinking" | "speaking" | "guiding" | "acting" | "blocked" | "killed";
export type VoiceState = "off" | "idle" | "listening" | "thinking" | "speaking" | "error";
export type VoiceBackendId = "gemini_live" | "subscription_cli" | "local_llm";
export type VoiceActivationMode = "push_to_talk" | "toggle" | "continuous";
export type CompanionCorner = "bottom-right" | "bottom-left" | "top-right" | "top-left";
export type CompanionTheme = "cyan" | "violet" | "emerald" | "amber" | "rose";

export interface BBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface UIElement {
  id: string;
  role: string;
  name: string;
  bbox: BBox;
  source: "tree" | "vlm" | "hybrid";
  value: string;
  enabled: boolean;
  focused: boolean;
  interactive: boolean;
  confidence: number;
}

export interface WindowContext {
  title: string;
  app_name: string;
  pid: number;
  hwnd: number;
  bbox: BBox | null;
  class_name: string;
  is_blacklisted: boolean;
  blacklist_reason: string | null;
}

export interface ScreenDiff {
  changed: boolean;
  diff_ratio: number;
  dirty_regions: BBox[];
  compute_ms: number;
  screen_width: number;
  screen_height: number;
}

export interface PerceptionTimings {
  tree_ms: number;
  diff_ms: number;
  vlm_ms: number;
  total_ms: number;
}

export interface PerceptionResult {
  window: WindowContext;
  elements: UIElement[];
  vlm_elements: UIElement[];
  mode_requested: PerceptionMode;
  mode_used: PerceptionMode;
  fallback_triggered: boolean;
  fallback_reason: string | null;
  diff: ScreenDiff | null;
  timings: PerceptionTimings;
  screenshot_b64: string | null;
  screenshot_width: number;
  screenshot_height: number;
  timestamp: string;
}

export interface VLMConfig {
  enabled?: boolean;
  provider_preset: string;
  base_url: string;
  model: string;
  api_key: string;
  timeout_s: number;
  max_image_dim: number;
  grounding_template: string;
  custom_system_prompt: string;
  custom_user_prompt: string;
  temperature: number;
  max_tokens: number;
}

export interface PerceptionConfig {
  default_mode: PerceptionMode;
  ocr_enabled: boolean;
  ocr_language: string;
  min_tree_elements: number;
  max_tree_elements: number;
  max_tree_depth: number;
  tree_timeout_ms: number;
  fallback_on_query_miss: boolean;
  fallback_window_classes: string[];
}

export interface OcrInfo {
  available: boolean;
  engine: string;
  enabled: boolean;
  language: string;
  available_languages: string[];
}

export interface SafetyConfig {
  mode: SafetyMode;
  blacklist_apps: string[];
  blacklist_title_patterns: string[];
  double_esc_window_ms: number;
  mouse_override_px: number;
  preview_before_act_ms: number;
  require_verification: boolean;
  protected_apps?: string[];
  block_close_protected_apps?: boolean;
  block_destructive_hotkeys?: boolean;
  custom_safety_rules?: string;
}

export interface OverlayConfig {
  enabled: boolean;
  backend: "auto" | "qt" | "tk";
  default_duration_ms: number;
  tree_color: string;
  vlm_color: string;
  act_color: string;
}

export interface CompanionConfig {
  enabled: boolean;
  corner: CompanionCorner;
  size: number;
  opacity: number;
  show_status_bubble: boolean;
  label: string;
  theme: CompanionTheme;
  avatar_path: string;
  show_ghost_cursor: boolean;
  show_keycap_hud: boolean;
}

export interface VoiceConfig {
  enabled: boolean;
  backend: VoiceBackendId;
  brain_delegation?: "direct" | "subscription_cli";
  activation_mode: VoiceActivationMode;
  ptt_hotkey: string;
  input_device: string;
  output_device: string;
  gemini_api_key: string;
  gemini_model: string;
  gemini_voice: string;
  text_only?: boolean;
  cli_model?: string;
  cli_reasoning_effort?: "low" | "medium" | "high";
  cli_provider: "agy" | "claude" | "codex" | "custom";
  cli_custom_command: string;
  cli_timeout_s: number;
  local_llm_base_url: string;
  local_llm_model: string;
  local_llm_api_key: string;
  stt_engine: "auto" | "faster_whisper" | "openai_compatible";
  stt_model: string;
  stt_language: string;
  stt_endpoint: string;
  stt_api_key: string;
  tts_engine: "auto" | "edge_neural" | "os_native" | "openai_compatible" | "none";
  tts_voice: string;
  tts_endpoint: string;
  tts_api_key: string;
  barge_in: boolean;
  auto_sleep_seconds: number;
  system_prompt: string;
}

export interface DeskPilotConfig {
  vlm: VLMConfig;
  perception: PerceptionConfig;
  safety: SafetyConfig;
  overlay: OverlayConfig;
  companion: CompanionConfig;
  daemon: { host: string; port: number };
  voice: VoiceConfig;
}

export interface CompanionState {
  enabled: boolean;
  mood: CompanionMood;
  status_text: string;
  safety_mode: SafetyMode;
  killed: boolean;
  audio_level?: number;
}

export interface VoiceTranscriptItem {
  id: string;
  role: "user" | "assistant" | "tool" | "system";
  text: string;
  timestamp: string;
  backend: string;
}

export interface VoiceStatus {
  enabled: boolean;
  running: boolean;
  state: VoiceState;
  backend: VoiceBackendId;
  activation_mode: VoiceActivationMode;
  audio_level: number;
  ptt_active: boolean;
  error: string | null;
  transcript: VoiceTranscriptItem[];
}

export interface VoiceCliInfo {
  models?: { id: string; name: string }[];
  id: string;
  name: string;
  installed: boolean;
  path: string;
  install_hint: string;
  login_hint?: string;
  auth_note?: string;
  signed_in?: boolean | null;
  auth_status?: string;
}

export interface VoiceAudioDevice {
  id: number;
  name: string;
  is_default: boolean;
}

export interface VoiceCapabilities {
  audio_available: boolean;
  devices: { inputs: VoiceAudioDevice[]; outputs: VoiceAudioDevice[] };
  clis: VoiceCliInfo[];
  stt: {
    faster_whisper_installed: boolean;
    openai_endpoint_configured: boolean;
    ready: boolean;
    engines: string[];
  };
  tts: {
    edge_neural_available?: boolean;
    neural_voices?: { id: string; label: string }[];
    os_native_available: boolean;
    os_native_engine: string;
    openai_endpoint_configured: boolean;
    ready: boolean;
  };
  tools_count: number;
}

export interface SafetySnapshot {
  mode: SafetyMode;
  killed: boolean;
  kill_reason: string | null;
  killed_at: string | null;
  blacklist_apps: string[];
  blacklist_title_patterns: string[];
  double_esc_window_ms: number;
  mouse_override_px: number;
}

export interface PlatformCapabilities {
  platform_name: string;
  os_display: string;
  accessibility: boolean;
  screen_capture: boolean;
  input_injection: boolean;
  overlay: boolean;
  companion_widget: boolean;
  kill_switch: boolean;
  notes: string;
}

export interface HealthResponse {
  status: string;
  version: string;
  capabilities: PlatformCapabilities;
  safety: SafetySnapshot;
  companion: CompanionState;
  voice?: VoiceStatus;
}

export interface VLMTestResult {
  ok: boolean;
  base_url: string;
  model: string;
  latency_ms: number;
  available_models: string[];
  model_found: boolean;
  error: string | null;
}

export interface ProviderPreset {
  id: string;
  name: string;
  base_url: string;
  default_model: string;
  suggested_models: string[];
  notes: string;
}

export interface GroundingTemplate {
  id: string;
  name: string;
  coordinate_mode: string;
  system_prompt: string;
  user_prompt_all: string;
  user_prompt_target: string;
}

export interface AuditEntry {
  id: string;
  timestamp: string;
  category: string;
  event: string;
  status: string;
  window_title: string;
  app_name: string;
  summary: string;
  duration_ms: number;
  details: Record<string, unknown>;
}

export interface McpSnippet {
  title: string;
  description: string;
  code: string;
}
