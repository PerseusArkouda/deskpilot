import { useCallback, useEffect, useState, type KeyboardEvent } from "react";
import { Loader2, Mic, RefreshCw, Settings, Shield, WifiOff } from "lucide-react";
import { api, createEventSocket } from "./api/client";
import { HeaderBar } from "./components/HeaderBar";
import { HomeAssistant } from "./components/HomeAssistant";
import { OnboardingWizard } from "./components/OnboardingWizard";
import { SafetyControls } from "./components/SafetyControls";
import { SettingsHub, type SettingsSubTab } from "./components/SettingsHub";
import { AccessibilityProvider, useAccessibility } from "./contexts/AccessibilityContext";
import type {
  AuditEntry,
  CompanionState,
  DeskPilotConfig,
  OcrInfo,
  SafetyMode,
  SafetySnapshot,
  VoiceStatus,
  VoiceTranscriptItem,
} from "./types/deskpilot";

type PrimaryTab = "home" | "safety" | "settings";

const ONBOARDING_KEY = "deskpilot_onboarding_done";

function CockpitContent() {
  const { t } = useAccessibility();
  const [tab, setTab] = useState<PrimaryTab>("home");
  const [settingsSubTab, setSettingsSubTab] = useState<SettingsSubTab>("voice");
  const [wsConnected, setWsConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const [safety, setSafety] = useState<SafetySnapshot | null>(null);
  const [companion, setCompanion] = useState<CompanionState | null>(null);
  const [config, setConfig] = useState<DeskPilotConfig | null>(null);
  const [ocrInfo, setOcrInfo] = useState<OcrInfo | null>(null);
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(null);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>([]);

  const [showWizard, setShowWizard] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(ONBOARDING_KEY) !== "1";
    } catch {
      return true;
    }
  });

  const loadInitialState = useCallback(async (isMounted?: () => boolean) => {
    setLoading(true);
    setLoadError(false);
    try {
      const [h, cfg] = await Promise.all([api.health(), api.getConfig()]);
      if (isMounted && !isMounted()) return;
      setSafety(h.safety);
      setCompanion(h.companion);
      if (h.voice) setVoiceStatus(h.voice);
      setConfig(cfg);
      void api
        .getOcrInfo()
        .then((info) => {
          if (!isMounted || isMounted()) setOcrInfo(info);
        })
        .catch(() => {});
      void api
        .getVoiceStatus()
        .then((st) => {
          if (!isMounted || isMounted()) setVoiceStatus(st);
        })
        .catch(() => {});
      void api
        .getAudit(150)
        .then((r) => {
          if (!isMounted || isMounted()) setAuditEntries(r.entries);
        })
        .catch(() => {});
    } catch {
      if (!isMounted || isMounted()) setLoadError(true);
    } finally {
      if (!isMounted || isMounted()) setLoading(false);
    }
  }, []);

  useEffect(() => {
    let disposed = false;
    void loadInitialState(() => !disposed);

    let ws: WebSocket | null = null;
    let timer: number | null = null;

    const connect = () => {
      if (disposed) return;
      ws = createEventSocket((ev) => {
        if (disposed) return;
        if (ev.type === "hello") {
          const p = ev.payload as {
            safety?: SafetySnapshot;
            companion?: CompanionState;
            voice?: VoiceStatus;
          };
          if (p.safety) setSafety(p.safety);
          if (p.companion) setCompanion(p.companion);
          if (p.voice) setVoiceStatus(p.voice);
        } else if (ev.type === "safety.mode_changed" || ev.type === "safety.kill_switch") {
          setSafety(ev.payload as unknown as SafetySnapshot);
        } else if (ev.type === "companion.updated") {
          setCompanion(ev.payload as unknown as CompanionState);
        } else if (ev.type === "voice.status") {
          setVoiceStatus(ev.payload as unknown as VoiceStatus);
        } else if (ev.type === "voice.transcript") {
          const item = ev.payload as unknown as VoiceTranscriptItem;
          setVoiceStatus((prev) =>
            prev
              ? { ...prev, transcript: [...prev.transcript, item].slice(-60) }
              : prev
          );
        } else if (ev.type === "config.updated") {
          setConfig(ev.payload as unknown as DeskPilotConfig);
        } else if (ev.type === "audit.entry") {
          const entry = ev.payload as unknown as AuditEntry;
          setAuditEntries((prev) => [entry, ...prev].slice(0, 300));
        }
      });
      ws.onopen = () => {
        if (disposed) return;
        setWsConnected(true);
        void api
          .getAudit(150)
          .then((r) => {
            if (!disposed) setAuditEntries(r.entries);
          })
          .catch(() => {});
      };
      ws.onclose = () => {
        if (disposed) return;
        setWsConnected(false);
        timer = window.setTimeout(connect, 2000);
      };
    };

    connect();
    return () => {
      disposed = true;
      if (timer) window.clearTimeout(timer);
      ws?.close();
    };
  }, [loadInitialState]);

  const handleModeChange = async (mode: SafetyMode) => {
    setActionError(null);
    try {
      const snap = await api.setSafetyMode(mode);
      setSafety(snap);
      setConfig((prev) => (prev ? { ...prev, safety: { ...prev.safety, mode } } : prev));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleToggleCompanion = async (enabled: boolean) => {
    setActionError(null);
    try {
      const res = await api.toggleCompanion(enabled);
      setCompanion(res.state);
      setConfig((prev) => (prev ? { ...prev, companion: res.config } : prev));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleKillSwitch = async () => {
    setActionError(null);
    try {
      const snap = await api.triggerKillSwitch("manual_dashboard");
      setSafety(snap);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleResetKillSwitch = async () => {
    setActionError(null);
    try {
      const snap = await api.resetKillSwitch();
      setSafety(snap);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleClearAudit = async () => {
    setActionError(null);
    try {
      await api.clearAudit();
      setAuditEntries([]);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const markOnboardingDone = () => {
    setShowWizard(false);
    try {
      window.localStorage.setItem(ONBOARDING_KEY, "1");
    } catch {
      // ignore storage errors
    }
  };

  const primaryTabs: { id: PrimaryTab; label: string; icon: typeof Mic }[] = [
    { id: "home", label: t("tabAssistant"), icon: Mic },
    { id: "safety", label: t("tabSafety"), icon: Shield },
    { id: "settings", label: t("tabSettings"), icon: Settings },
  ];

  const handleTabKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const idx = primaryTabs.findIndex((item) => item.id === tab);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = primaryTabs[(idx + 1) % primaryTabs.length];
      setTab(next.id);
      document.getElementById(`primary-tab-${next.id}`)?.focus();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = primaryTabs[(idx - 1 + primaryTabs.length) % primaryTabs.length];
      setTab(prev.id);
      document.getElementById(`primary-tab-${prev.id}`)?.focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      setTab(primaryTabs[0].id);
      document.getElementById(`primary-tab-${primaryTabs[0].id}`)?.focus();
    } else if (e.key === "End") {
      e.preventDefault();
      const last = primaryTabs[primaryTabs.length - 1];
      setTab(last.id);
      document.getElementById(`primary-tab-${last.id}`)?.focus();
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)]">
      <a href="#main-content" className="skip-link">
        {t("skipToMain")}
      </a>

      <HeaderBar
        wsConnected={wsConnected}
        safety={safety}
        companion={companion}
        onModeChange={(m) => void handleModeChange(m)}
        onToggleCompanion={(en) => void handleToggleCompanion(en)}
        onKillSwitch={() => void handleKillSwitch()}
        onResetKillSwitch={() => void handleResetKillSwitch()}
        onOpenWizard={() => setShowWizard(true)}
      />

      <main id="main-content" tabIndex={-1} className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
        {actionError && (
          <div
            role="alert"
            className="mb-4 rounded-none border border-l-4 border-[var(--danger-border)] bg-[var(--danger-soft)] px-4 py-3 text-sm font-semibold text-[var(--danger-text)]"
          >
            {actionError}
          </div>
        )}

        {loading && !config ? (
          <div
            role="status"
            aria-live="polite"
            className="dp-surface mx-auto flex max-w-lg flex-col items-center rounded-none p-8 text-center"
          >
            <Loader2 className="h-9 w-9 animate-spin text-[var(--accent)]" aria-hidden="true" />
            <h1 className="font-display mt-4 text-xl font-bold text-[var(--text-primary)]">
              {t("connectingTitle")}
            </h1>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("connectingDesc")}</p>
          </div>
        ) : loadError || !config ? (
          <div
            role="alert"
            className="dp-surface mx-auto flex max-w-lg flex-col items-center rounded-none border-l-4 border-l-[var(--danger)] p-8 text-center"
          >
            <WifiOff className="h-9 w-9 text-[var(--danger-icon)]" aria-hidden="true" />
            <h1 className="font-display mt-4 text-xl font-bold text-[var(--text-primary)]">
              {t("offlineTitle")}
            </h1>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("offlineDesc")}</p>
            <button
              type="button"
              onClick={() => void loadInitialState()}
              className="mt-5 inline-flex min-h-[48px] items-center gap-2 rounded-[2px] bg-[var(--accent)] px-6 py-2.5 text-sm font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              {t("retryConnection")}
            </button>
          </div>
        ) : showWizard ? (
          <OnboardingWizard
            config={config}
            ocrInfo={ocrInfo}
            safetyMode={safety?.mode ?? config.safety.mode}
            onModeChange={(m) => void handleModeChange(m)}
            onComplete={(saved, st) => {
              setConfig(saved);
              setSafety((prev) => (prev ? { ...prev, mode: saved.safety.mode } : prev));
              if (st) setVoiceStatus(st);
              markOnboardingDone();
              setTab("home");
            }}
            onSkip={markOnboardingDone}
          />
        ) : (
          <>
            {/* Editorial Underline Primary Tabs */}
            <nav aria-label={t("tabsLabel")} className="mb-6 border-b border-[var(--border-subtle)]">
              <div
                role="tablist"
                aria-label={t("tabsLabel")}
                onKeyDown={handleTabKeyDown}
                className="flex flex-wrap gap-1 sm:gap-6"
              >
                {primaryTabs.map(({ id, label, icon: Icon }) => {
                  const active = tab === id;
                  return (
                    <button
                      key={id}
                      id={`primary-tab-${id}`}
                      role="tab"
                      type="button"
                      aria-selected={active}
                      aria-controls={`primary-panel-${id}`}
                      tabIndex={active ? 0 : -1}
                      onClick={() => setTab(id)}
                      className={`-mb-px inline-flex min-h-[48px] items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-bold transition cursor-pointer ${
                        active
                          ? "border-[var(--accent)] text-[var(--text-primary)]"
                          : "border-transparent text-[var(--text-muted)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      <Icon
                        className={`h-4 w-4 shrink-0 ${
                          active ? "text-[var(--accent)]" : ""
                        }`}
                        aria-hidden="true"
                      />
                      <span>{label}</span>
                    </button>
                  );
                })}
              </div>
            </nav>

            <div
              id={`primary-panel-${tab}`}
              role="tabpanel"
              aria-labelledby={`primary-tab-${tab}`}
              tabIndex={0}
            >
              {tab === "home" && (
                <HomeAssistant
                  config={config}
                  voiceStatus={voiceStatus}
                  killed={safety?.killed ?? false}
                  onConfigSaved={(saved) => setConfig(saved)}
                  onVoiceStatus={(st) => setVoiceStatus(st)}
                  onOpenWizard={() => setShowWizard(true)}
                  onOpenVoiceSettings={() => {
                    setSettingsSubTab("voice");
                    setTab("settings");
                  }}
                />
              )}

              {tab === "safety" && (
                <SafetyControls
                  config={config}
                  onConfigSaved={(saved) => setConfig(saved)}
                  onModeChange={(m) => void handleModeChange(m)}
                />
              )}

              {tab === "settings" && (
                <SettingsHub
                  config={config}
                  safetyMode={safety?.mode ?? "guide"}
                  auditEntries={auditEntries}
                  initialSubTab={settingsSubTab}
                  onConfigSaved={(saved) => setConfig(saved)}
                  onVoiceStatus={(st) => setVoiceStatus(st)}
                  onClearAudit={() => void handleClearAudit()}
                  onOpenWizard={() => setShowWizard(true)}
                />
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}

export function App() {
  return (
    <AccessibilityProvider>
      <CockpitContent />
    </AccessibilityProvider>
  );
}

export default App;
