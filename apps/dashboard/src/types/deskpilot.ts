export type SafetyMode = "guide" | "act";
export type PerceptionMode = "auto" | "tree" | "vision" | "compare";
export type CompanionMood = "idle" | "scanning" | "thinking" | "guiding" | "acting" | "blocked" | "killed";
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

export interface DeskPilotConfig {
  vlm: VLMConfig;
  perception: PerceptionConfig;
  safety: SafetyConfig;
  overlay: OverlayConfig;
  companion: CompanionConfig;
  daemon: { host: string; port: number };
}

export interface CompanionState {
  enabled: boolean;
  mood: CompanionMood;
  status_text: string;
  safety_mode: SafetyMode;
  killed: boolean;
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
