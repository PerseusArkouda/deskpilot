import type {
  AuditEntry,
  CompanionConfig,
  CompanionMood,
  CompanionState,
  DeskPilotConfig,
  GroundingTemplate,
  HealthResponse,
  McpSnippet,
  OcrInfo,
  PerceptionMode,
  PerceptionResult,
  ProviderPreset,
  SafetyMode,
  SafetySnapshot,
  VLMTestResult,
  VoiceCapabilities,
  VoiceStatus,
} from "../types/deskpilot";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${text}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthResponse>("/api/v1/health"),
  getConfig: () => request<DeskPilotConfig>("/api/v1/config"),
  saveConfig: (cfg: DeskPilotConfig) =>
    request<DeskPilotConfig>("/api/v1/config", { method: "PUT", body: JSON.stringify(cfg) }),
  getVlmPresets: () =>
    request<{ providers: ProviderPreset[]; templates: GroundingTemplate[] }>("/api/v1/vlm/presets"),
  testVlm: () => request<VLMTestResult>("/api/v1/vlm/test", { method: "POST" }),
  listVlmModels: () =>
    request<{ ok: boolean; models: string[]; error?: string }>("/api/v1/vlm/models"),
  getOcrInfo: () => request<OcrInfo>("/api/v1/perception/ocr"),
  refreshOcrInfo: () => request<OcrInfo>("/api/v1/perception/ocr/refresh", { method: "POST" }),
  openLanguageSettings: () =>
    request<{ ok: boolean; message: string }>("/api/v1/system/open-language-settings", {
      method: "POST",
    }),
  inspectScreen: (payload: {
    mode: PerceptionMode;
    query?: string;
    include_screenshot?: boolean;
  }) =>
    request<PerceptionResult>("/api/v1/perception/inspect", {
      method: "POST",
      body: JSON.stringify({
        mode: payload.mode,
        query: payload.query || null,
        max_elements: 70,
        include_diff: true,
        include_screenshot: payload.include_screenshot ?? true,
        compact: false,
      }),
    }),
  showOverlay: (payload: {
    label: string;
    element_id?: string;
    x?: number;
    y?: number;
    width?: number;
    height?: number;
    style?: string;
    color?: string;
    duration_ms?: number;
  }) =>
    request<{ shown: boolean }>("/api/v1/overlay/show", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  annotateScreen: (payload: {
    items: Record<string, unknown>[];
    coord_space?: "pixel" | "norm1000";
    clear_existing?: boolean;
  }) =>
    request<{ drawn: number }>("/api/v1/overlay/annotate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  demoCursor: () =>
    request<{ shown: boolean }>("/api/v1/overlay/cursor-demo", { method: "POST" }),
  clearOverlay: () => request<{ cleared: boolean }>("/api/v1/overlay/clear", { method: "POST" }),
  executeAction: (payload: {
    action: string;
    element_id?: string;
    x?: number;
    y?: number;
    label?: string;
  }) =>
    request<{ ok: boolean; status: string; message: string }>("/api/v1/actions/execute", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  setSafetyMode: (mode: SafetyMode) =>
    request<SafetySnapshot>("/api/v1/safety/mode", {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  triggerKillSwitch: (reason = "manual_dashboard") =>
    request<SafetySnapshot>("/api/v1/safety/kill-switch/trigger", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  resetKillSwitch: () =>
    request<SafetySnapshot>("/api/v1/safety/kill-switch/reset", { method: "POST" }),
  updateBlacklist: (blacklist_apps: string[], blacklist_title_patterns: string[]) =>
    request<SafetySnapshot>("/api/v1/safety/blacklist", {
      method: "PUT",
      body: JSON.stringify({ blacklist_apps, blacklist_title_patterns }),
    }),
  toggleCompanion: (enabled: boolean) =>
    request<{ state: CompanionState; config: CompanionConfig }>("/api/v1/companion/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  updateCompanionConfig: (cfg: CompanionConfig) =>
    request<{ state: CompanionState; config: CompanionConfig }>("/api/v1/companion/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  previewCompanionMood: (mood: CompanionMood, status_text: string) =>
    request<CompanionState>("/api/v1/companion/mood", {
      method: "POST",
      body: JSON.stringify({ mood, status_text }),
    }),
  uploadCompanionAvatar: (filename: string, data_b64: string) =>
    request<{ state: CompanionState; config: CompanionConfig }>("/api/v1/companion/avatar", {
      method: "POST",
      body: JSON.stringify({ filename, data_b64 }),
    }),
  clearCompanionAvatar: () =>
    request<{ state: CompanionState; config: CompanionConfig }>("/api/v1/companion/avatar", {
      method: "DELETE",
    }),
  getAudit: (limit = 150) => request<{ entries: AuditEntry[] }>(`/api/v1/audit?limit=${limit}`),
  clearAudit: () => request<{ cleared: boolean }>("/api/v1/audit", { method: "DELETE" }),
  getMcpSnippets: () => request<{ snippets: Record<string, McpSnippet> }>("/api/v1/mcp/snippets"),
  getVoiceStatus: () => request<VoiceStatus>("/api/v1/voice/status"),
  getVoiceCapabilities: (refresh = false) =>
    request<VoiceCapabilities>(
      refresh ? "/api/v1/voice/capabilities?refresh=true" : "/api/v1/voice/capabilities"
    ),
  startVoice: () => request<VoiceStatus>("/api/v1/voice/start", { method: "POST" }),
  stopVoice: () => request<VoiceStatus>("/api/v1/voice/stop", { method: "POST" }),
  setVoicePtt: (active: boolean) =>
    request<VoiceStatus>("/api/v1/voice/ptt", {
      method: "POST",
      body: JSON.stringify({ active }),
    }),
  toggleVoice: () => request<VoiceStatus>("/api/v1/voice/toggle", { method: "POST" }),
  sendVoiceText: (text: string) =>
    request<VoiceStatus>("/api/v1/voice/text", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  interruptVoice: () => request<VoiceStatus>("/api/v1/voice/interrupt", { method: "POST" }),
  testVoiceAudio: () =>
    request<{ ok: boolean; chime_played: boolean; inputs: number; outputs: number }>(
      "/api/v1/voice/test-audio",
      { method: "POST" }
    ),
  openCliLogin: (provider: string) =>
    request<{ ok: boolean; provider: string; message: string }>("/api/v1/voice/cli-login", {
      method: "POST",
      body: JSON.stringify({ provider }),
    }),
};

export function createEventSocket(onEvent: (ev: { type: string; payload: Record<string, unknown> }) => void): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/ws/events`);
  ws.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data);
      onEvent(parsed);
    } catch {
      // ignore malformed frames
    }
  };
  return ws;
}
