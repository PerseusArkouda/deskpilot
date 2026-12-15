import { useEffect, useState } from "react";
import { Cpu, Eye, Plug, ScrollText, Shield } from "lucide-react";
import { api, createEventSocket } from "./api/client";
import { AuditLog } from "./components/AuditLog";
import { HeaderBar } from "./components/HeaderBar";
import { McpHub } from "./components/McpHub";
import { PerceptionInspector } from "./components/PerceptionInspector";
import { SafetyControls } from "./components/SafetyControls";
import { SetupGuide } from "./components/SetupGuide";
import { VlmSettings } from "./components/VlmSettings";
import type {
  AuditEntry,
  CompanionState,
  DeskPilotConfig,
  OcrInfo,
  PlatformCapabilities,
  SafetyMode,
  SafetySnapshot,
} from "./types/deskpilot";

type TabId = "inspector" | "vlm" | "safety" | "audit" | "mcp";

const TABS: { id: TabId; label: string; icon: typeof Eye }[] = [
  { id: "inspector", label: "Live Inspector", icon: Eye },
  { id: "vlm", label: "VLM & Perception", icon: Cpu },
  { id: "safety", label: "Safety & Companion", icon: Shield },
  { id: "audit", label: "Audit Log", icon: ScrollText },
  { id: "mcp", label: "MCP Integration", icon: Plug },
];

export function App() {
  const [tab, setTab] = useState<TabId>("inspector");
  const [wsConnected, setWsConnected] = useState(false);
  const [capabilities, setCapabilities] = useState<PlatformCapabilities | null>(null);
  const [safety, setSafety] = useState<SafetySnapshot | null>(null);
  const [companion, setCompanion] = useState<CompanionState | null>(null);
  const [config, setConfig] = useState<DeskPilotConfig | null>(null);
  const [ocrInfo, setOcrInfo] = useState<OcrInfo | null>(null);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>([]);
  const [showGuide, setShowGuide] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("deskpilot_setup_dismissed") !== "1";
    } catch {
      return true;
    }
  });

  useEffect(() => {
    void api.health().then((h) => {
      setCapabilities(h.capabilities);
      setSafety(h.safety);
      setCompanion(h.companion);
    });
    void api.getConfig().then(setConfig);
    void api.getOcrInfo().then(setOcrInfo).catch(() => {});
    void api.getAudit(150).then((r) => setAuditEntries(r.entries));

    let ws: WebSocket | null = null;
    let timer: number | null = null;
    let disposed = false;

    const connect = () => {
      if (disposed) return;
      ws = createEventSocket((ev) => {
        if (ev.type === "hello") {
          const p = ev.payload as { safety?: SafetySnapshot; companion?: CompanionState };
          if (p.safety) setSafety(p.safety);
          if (p.companion) setCompanion(p.companion);
        } else if (ev.type === "safety.mode_changed" || ev.type === "safety.kill_switch") {
          setSafety(ev.payload as unknown as SafetySnapshot);
        } else if (ev.type === "companion.updated") {
          setCompanion(ev.payload as unknown as CompanionState);
        } else if (ev.type === "config.updated") {
          setConfig(ev.payload as unknown as DeskPilotConfig);
        } else if (ev.type === "audit.entry") {
          const entry = ev.payload as unknown as AuditEntry;
          setAuditEntries((prev) => [entry, ...prev].slice(0, 300));
        }
      });
      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => {
        setWsConnected(false);
        if (!disposed) {
          timer = window.setTimeout(connect, 2000);
        }
      };
    };

    connect();
    return () => {
      disposed = true;
      if (timer) window.clearTimeout(timer);
      ws?.close();
    };
  }, []);

  const handleModeChange = async (mode: SafetyMode) => {
    const snap = await api.setSafetyMode(mode);
    setSafety(snap);
    if (config) {
      setConfig({ ...config, safety: { ...config.safety, mode } });
    }
  };

  const handleToggleCompanion = async (enabled: boolean) => {
    const res = await api.toggleCompanion(enabled);
    setCompanion(res.state);
    if (config) {
      setConfig({ ...config, companion: res.config });
    }
  };

  const handleKillSwitch = async () => {
    const snap = await api.triggerKillSwitch("manual_dashboard");
    setSafety(snap);
  };

  const handleResetKillSwitch = async () => {
    const snap = await api.resetKillSwitch();
    setSafety(snap);
  };

  const handleToggleGuide = () => {
    const next = !showGuide;
    setShowGuide(next);
    try {
      window.localStorage.setItem("deskpilot_setup_dismissed", next ? "0" : "1");
    } catch {
      // ignore storage errors
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <HeaderBar
        wsConnected={wsConnected}
        capabilities={capabilities}
        safety={safety}
        companion={companion}
        showGuide={showGuide}
        onToggleGuide={handleToggleGuide}
        onModeChange={(m) => void handleModeChange(m)}
        onToggleCompanion={(en) => void handleToggleCompanion(en)}
        onKillSwitch={() => void handleKillSwitch()}
        onResetKillSwitch={() => void handleResetKillSwitch()}
      />

      <main className="mx-auto max-w-7xl px-4 py-5">
        {showGuide && (
          <SetupGuide
            config={config}
            ocrInfo={ocrInfo}
            safety={safety}
            onNavigateTab={(t) => setTab(t)}
            onDismiss={handleToggleGuide}
          />
        )}
        <nav className="mb-5 flex flex-wrap gap-2 border-b border-slate-800 pb-3">
          {TABS.map(({ id, label, icon: Icon }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium transition cursor-pointer ${
                  active
                    ? "bg-slate-800 text-white ring-1 ring-slate-700"
                    : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                }`}
              >
                <Icon className={`h-4 w-4 ${active ? "text-emerald-400" : ""}`} />
                {label}
              </button>
            );
          })}
        </nav>

        {tab === "inspector" && <PerceptionInspector safetyMode={safety?.mode ?? "guide"} />}
        {tab === "vlm" && config && (
          <VlmSettings config={config} onConfigSaved={(saved) => setConfig(saved)} />
        )}
        {tab === "safety" && config && (
          <SafetyControls
            config={config}
            onConfigSaved={(saved) => setConfig(saved)}
            onModeChange={(m) => void handleModeChange(m)}
          />
        )}
        {tab === "audit" && (
          <AuditLog
            entries={auditEntries}
            onClear={() => {
              void api.clearAudit().then(() => setAuditEntries([]));
            }}
          />
        )}
        {tab === "mcp" && <McpHub />}
      </main>
    </div>
  );
}

export default App;
