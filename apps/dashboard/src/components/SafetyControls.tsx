import { useEffect, useId, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Bot,
  ChevronDown,
  ChevronUp,
  Lock,
  MousePointer,
  PenTool,
  Plus,
  Shield,
  Sparkles,
  Trash2,
  Upload,
  Zap,
} from "lucide-react";
import { api } from "../api/client";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type {
  CompanionConfig,
  CompanionCorner,
  CompanionMood,
  CompanionTheme,
  DeskPilotConfig,
  SafetyMode,
} from "../types/deskpilot";

interface SafetyControlsProps {
  config: DeskPilotConfig;
  onConfigSaved: (cfg: DeskPilotConfig) => void;
  onModeChange: (mode: SafetyMode) => void;
}

const PRESET_PACKS: {
  id: "passwords" | "banking" | "private";
  apps: string[];
  patterns: string[];
}[] = [
  {
    id: "passwords",
    apps: ["1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane", "credentialui"],
    patterns: ["(?i)password", "(?i)1password", "(?i)bitwarden"],
  },
  {
    id: "banking",
    apps: [],
    patterns: ["(?i)bank(ing)?", "(?i)wallet|seed phrase", "(?i)revolut|paypal|stripe"],
  },
  {
    id: "private",
    apps: [],
    patterns: ["(?i)private browsing", "(?i)incognito", "(?i)inprivate"],
  },
];

export function SafetyControls({
  config,
  onConfigSaved,
  onModeChange,
}: SafetyControlsProps) {
  const { t } = useAccessibility();
  const [apps, setApps] = useState<string[]>(config.safety.blacklist_apps);
  const [patterns, setPatterns] = useState<string[]>(config.safety.blacklist_title_patterns);
  const [newApp, setNewApp] = useState("");
  const [newPattern, setNewPattern] = useState("");
  const [companion, setCompanion] = useState<CompanionConfig>(config.companion);
  const [companionName, setCompanionName] = useState(config.companion.label);
  const [escWindow, setEscWindow] = useState(config.safety.double_esc_window_ms);
  const [mousePx, setMousePx] = useState(config.safety.mouse_override_px);
  const [protectedApps, setProtectedApps] = useState<string[]>(
    config.safety.protected_apps ?? ["firefox", "chrome", "msedge", "brave"]
  );
  const [newProtectedApp, setNewProtectedApp] = useState("");
  const [blockCloseProtected, setBlockCloseProtected] = useState<boolean>(
    config.safety.block_close_protected_apps ?? true
  );
  const [blockDestructiveHotkeys, setBlockDestructiveHotkeys] = useState<boolean>(
    config.safety.block_destructive_hotkeys ?? true
  );
  const [customSafetyRules, setCustomSafetyRules] = useState<string>(
    config.safety.custom_safety_rules ?? ""
  );
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [notice, setNotice] = useState<{ text: string; isError: boolean } | null>(null);
  const colorGroupId = useId();

  useEffect(() => {
    setApps(config.safety.blacklist_apps);
    setPatterns(config.safety.blacklist_title_patterns);
    setCompanion(config.companion);
    setCompanionName(config.companion.label);
    setEscWindow(config.safety.double_esc_window_ms);
    setMousePx(config.safety.mouse_override_px);
    setProtectedApps(config.safety.protected_apps ?? ["firefox", "chrome", "msedge", "brave"]);
    setBlockCloseProtected(config.safety.block_close_protected_apps ?? true);
    setBlockDestructiveHotkeys(config.safety.block_destructive_hotkeys ?? true);
    setCustomSafetyRules(config.safety.custom_safety_rules ?? "");
  }, [config]);

  const themeSwatches: { id: CompanionTheme; label: string; dot: string }[] = [
    { id: "cyan", label: t("colorCyan"), dot: "bg-cyan-500" },
    { id: "violet", label: t("colorViolet"), dot: "bg-violet-500" },
    { id: "emerald", label: t("colorEmerald"), dot: "bg-emerald-500" },
    { id: "amber", label: t("colorAmber"), dot: "bg-amber-500" },
    { id: "rose", label: t("colorRose"), dot: "bg-rose-500" },
  ];

  const moodOptions: { id: CompanionMood; label: string }[] = [
    { id: "idle", label: t("moodIdle") },
    { id: "scanning", label: t("moodScanning") },
    { id: "thinking", label: t("moodThinking") },
    { id: "guiding", label: t("moodGuiding") },
    { id: "acting", label: t("moodActing") },
    { id: "blocked", label: t("moodBlocked") },
  ];

  const showSuccess = (text: string) => setNotice({ text, isError: false });
  const showError = (err: unknown) =>
    setNotice({ text: err instanceof Error ? err.message : String(err), isError: true });

  const saveBlacklistAndThresholds = async (nextApps = apps, nextPatterns = patterns) => {
    try {
      const updated: DeskPilotConfig = {
        ...config,
        safety: {
          ...config.safety,
          blacklist_apps: nextApps,
          blacklist_title_patterns: nextPatterns,
          double_esc_window_ms: escWindow,
          mouse_override_px: mousePx,
          protected_apps: protectedApps,
          block_close_protected_apps: blockCloseProtected,
          block_destructive_hotkeys: blockDestructiveHotkeys,
          custom_safety_rules: customSafetyRules,
        },
      };
      const saved = await api.saveConfig(updated);
      onConfigSaved(saved);
      showSuccess(t("settingsSaved"));
    } catch (err) {
      showError(err);
    }
  };

  const saveCompanion = async (next: CompanionConfig) => {
    setCompanion(next);
    try {
      await api.updateCompanionConfig(next);
      onConfigSaved({ ...config, companion: next });
      showSuccess(t("settingsSaved"));
    } catch (err) {
      showError(err);
    }
  };

  const applyPresetPack = async (packId: "passwords" | "banking" | "private") => {
    const pack = PRESET_PACKS.find((p) => p.id === packId);
    if (!pack) return;
    const mergedApps = Array.from(new Set([...apps, ...pack.apps]));
    const mergedPatterns = Array.from(new Set([...patterns, ...pack.patterns]));
    setApps(mergedApps);
    setPatterns(mergedPatterns);
    await saveBlacklistAndThresholds(mergedApps, mergedPatterns);
  };

  const testOverlay = async () => {
    try {
      await api.showOverlay({
        label: t("overlayDemoLabel"),
        x: 180,
        y: 140,
        width: 260,
        height: 70,
        style: "arrow",
        color: "#10b981",
        duration_ms: 4000,
      });
      showSuccess(t("safetyTestHighlight"));
    } catch (err) {
      showError(err);
    }
  };

  const testWhiteboard = async () => {
    try {
      await api.annotateScreen({
        coord_space: "norm1000",
        clear_existing: true,
        items: [
          { style: "spotlight", x: 350, y: 220, width: 300, height: 150, label: t("overlayDemoSpotlight"), color: "#22d3ee", duration_ms: 5500 },
          { style: "circle", x: 210, y: 420, width: 120, height: 120, label: t("overlayDemoCircle"), color: "#f59e0b", duration_ms: 5500 },
          { style: "highlight", x: 160, y: 600, width: 280, height: 42, label: t("overlayDemoHighlight"), color: "#fde047", duration_ms: 5500 },
          { style: "arrow", x: 500, y: 295, arrow_from: [700, 440], label: t("overlayDemoArrow"), color: "#34d399", duration_ms: 5500 },
          { style: "note", x: 660, y: 450, title: companion.label || t("appName"), label: t("overlayDemoNote"), color: "#a855f7", duration_ms: 5500 },
        ],
      });
      showSuccess(t("testWhiteboard"));
    } catch (err) {
      showError(err);
    }
  };

  const testCursorDemo = async () => {
    try {
      await api.demoCursor();
      showSuccess(t("testGhostCursor"));
    } catch (err) {
      showError(err);
    }
  };

  const handleAvatarUpload = (e: ChangeEvent<HTMLInputElement>) => {
    const input = e.target;
    const file = input.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const result = typeof reader.result === "string" ? reader.result : "";
      if (!result) return;
      try {
        const res = await api.uploadCompanionAvatar(file.name, result);
        setCompanion(res.config);
        onConfigSaved({ ...config, companion: res.config });
        showSuccess(t("settingsSaved"));
      } catch (err) {
        showError(err);
      } finally {
        input.value = "";
      }
    };
    reader.readAsDataURL(file);
  };

  const handleAvatarClear = async () => {
    try {
      const res = await api.clearCompanionAvatar();
      setCompanion(res.config);
      onConfigSaved({ ...config, companion: res.config });
      showSuccess(t("settingsSaved"));
    } catch (err) {
      showError(err);
    }
  };

  const handleAddApp = (e: FormEvent) => {
    e.preventDefault();
    if (!newApp.trim()) return;
    const next = Array.from(new Set([...apps, newApp.trim()]));
    setApps(next);
    setNewApp("");
    void saveBlacklistAndThresholds(next, patterns);
  };

  const handleAddPattern = (e: FormEvent) => {
    e.preventDefault();
    if (!newPattern.trim()) return;
    const next = Array.from(new Set([...patterns, newPattern.trim()]));
    setPatterns(next);
    setNewPattern("");
    void saveBlacklistAndThresholds(apps, next);
  };

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl font-bold text-[var(--text-primary)]">
        {t("tabSafety")}
      </h1>

      {notice && (
        <div
          role={notice.isError ? "alert" : "status"}
          aria-live={notice.isError ? "assertive" : "polite"}
          className={`rounded-none border border-l-4 px-4 py-3 text-sm font-semibold ${
            notice.isError
              ? "border-[var(--danger-border)] bg-[var(--danger-soft)] text-[var(--danger-text)]"
              : "border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* Control Mode */}
      <section aria-labelledby="safety-mode-heading" className="dp-surface rounded-none p-5 sm:p-6">
        <h2
          id="safety-mode-heading"
          className="font-display border-b border-[var(--border-subtle)] pb-2.5 text-xl font-bold text-[var(--text-primary)]"
        >
          {t("safetySectionTitle")}
        </h2>
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          <button
            type="button"
            aria-pressed={config.safety.mode === "guide"}
            onClick={() => onModeChange("guide")}
            className={`rounded-none border p-4 text-left transition cursor-pointer ${
              config.safety.mode === "guide"
                ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                : "border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
            }`}
          >
            <div className="flex items-center gap-2 text-base font-bold text-[var(--text-primary)]">
              <Shield className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              {t("modeGuide")}
            </div>
            <p className="mt-1.5 text-sm text-[var(--text-secondary)]">{t("modeGuideDesc")}</p>
          </button>

          <button
            type="button"
            aria-pressed={config.safety.mode === "act"}
            onClick={() => onModeChange("act")}
            className={`rounded-none border p-4 text-left transition cursor-pointer ${
              config.safety.mode === "act"
                ? "border-[var(--info)] border-l-4 bg-[var(--info-soft)]"
                : "border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
            }`}
          >
            <div className="flex items-center gap-2 text-base font-bold text-[var(--text-primary)]">
              <Zap className="h-5 w-5 text-[var(--info)]" aria-hidden="true" />
              {t("modeAct")}
            </div>
            <p className="mt-1.5 text-sm text-[var(--text-secondary)]">{t("modeActDesc")}</p>
          </button>
        </div>
      </section>

      {/* AI Guardrails (ACT Mode) */}
      {config.safety.mode === "act" && (
        <section
          aria-labelledby="ai-guardrails-heading"
          className="dp-surface space-y-4 rounded-none p-5 sm:p-6"
        >
          <div className="border-b border-[var(--border-subtle)] pb-3">
            <h2
              id="ai-guardrails-heading"
              className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]"
            >
              <Shield className="h-5 w-5 text-[var(--info)]" aria-hidden="true" />
              AI Guardrails (ACT Mode)
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">
              Applies to all connected AI models (Voice, Codex/CLI, and MCP clients).
            </p>
          </div>

          <div className="flex flex-col gap-2.5">
            <label className="inline-flex min-h-[36px] cursor-pointer items-center gap-2.5 text-sm text-[var(--text-primary)]">
              <input
                type="checkbox"
                checked={blockCloseProtected}
                onChange={(e) => {
                  const v = e.target.checked;
                  setBlockCloseProtected(v);
                  void api.saveConfig({
                    ...config,
                    safety: { ...config.safety, block_close_protected_apps: v },
                  }).then(onConfigSaved).catch(showError);
                }}
                className="h-5 w-5 accent-[var(--accent)]"
              />
              Protect listed apps from accidental window closing
            </label>
            <label className="inline-flex min-h-[36px] cursor-pointer items-center gap-2.5 text-sm text-[var(--text-primary)]">
              <input
                type="checkbox"
                checked={blockDestructiveHotkeys}
                onChange={(e) => {
                  const v = e.target.checked;
                  setBlockDestructiveHotkeys(v);
                  void api.saveConfig({
                    ...config,
                    safety: { ...config.safety, block_destructive_hotkeys: v },
                  }).then(onConfigSaved).catch(showError);
                }}
                className="h-5 w-5 accent-[var(--accent)]"
              />
              Block destructive hotkeys (Alt+F4, Ctrl+Q, Ctrl+Shift+W) on protected apps
            </label>
          </div>

          <div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!newProtectedApp.trim()) return;
                const next = Array.from(new Set([...protectedApps, newProtectedApp.trim()]));
                setProtectedApps(next);
                setNewProtectedApp("");
                void api.saveConfig({
                  ...config,
                  safety: { ...config.safety, protected_apps: next },
                }).then((saved) => { onConfigSaved(saved); showSuccess(t("settingsSaved")); }).catch(showError);
              }}
            >
              <label htmlFor="protected-app-input" className="dp-kicker mb-1.5 block">
                Protected Apps (never auto-closed)
              </label>
              <div className="flex gap-2">
                <input
                  id="protected-app-input"
                  value={newProtectedApp}
                  onChange={(e) => setNewProtectedApp(e.target.value)}
                  placeholder="e.g. firefox, chrome, code, premiere"
                  className="dp-input min-h-[44px] flex-1 rounded-[2px] px-3 py-2 text-sm"
                />
                <button
                  type="submit"
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] bg-[var(--accent)] px-3.5 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  {t("addButton")}
                </button>
              </div>
            </form>
            <div className="mt-2.5 flex flex-wrap gap-2">
              {protectedApps.map((app) => (
                <span
                  key={app}
                  className="inline-flex min-h-[40px] items-center gap-1 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] pl-3 pr-1 font-mono text-xs text-[var(--text-primary)]"
                >
                  <span>{app}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${app}`}
                    onClick={() => {
                      const next = protectedApps.filter((a) => a !== app);
                      setProtectedApps(next);
                      void api.saveConfig({
                        ...config,
                        safety: { ...config.safety, protected_apps: next },
                      }).then((saved) => { onConfigSaved(saved); showSuccess(t("settingsSaved")); }).catch(showError);
                    }}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-[2px] text-[var(--text-muted)] hover:text-[var(--danger-icon)] cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                  </button>
                </span>
              ))}
            </div>
          </div>

          <div>
            <label htmlFor="custom-safety-rules" className="dp-kicker mb-1.5 block">
              Custom Safety & Behavior Rules (All AI Models)
            </label>
            <textarea
              id="custom-safety-rules"
              rows={3}
              value={customSafetyRules}
              onChange={(e) => setCustomSafetyRules(e.target.value)}
              placeholder="e.g. Never close browser tabs, edit, or delete files/folders without asking for confirmation first."
              className="dp-input w-full rounded-[2px] px-3 py-2 text-sm"
            />
            <div className="mt-2 flex justify-end">
              <button
                type="button"
                onClick={() => void saveBlacklistAndThresholds()}
                className="min-h-[40px] rounded-[2px] bg-[var(--accent)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
              >
                {t("saveSafetyRules")}
              </button>
            </div>
          </div>
        </section>
      )}

      {/* Floating Desktop Companion */}
      <section
        aria-labelledby="companion-heading"
        className="dp-surface space-y-5 rounded-none p-5 sm:p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
          <div>
            <h2
              id="companion-heading"
              className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]"
            >
              <Bot className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              {t("safetyOrbTitle")}
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("safetyOrbDesc")}</p>
          </div>
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)]">
            <input
              type="checkbox"
              checked={companion.enabled}
              onChange={(e) => void saveCompanion({ ...companion, enabled: e.target.checked })}
              className="h-5 w-5 accent-[var(--accent)]"
            />
            {t("safetyOrbVisible")}
          </label>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="companion-name-input" className="dp-kicker block">
              {t("safetyOrbName")}
            </label>
            <div className="mt-1.5 flex gap-2">
              <input
                id="companion-name-input"
                value={companionName}
                maxLength={24}
                onChange={(e) => setCompanionName(e.target.value)}
                className="dp-input min-h-[44px] flex-1 rounded-[2px] px-3 py-2 text-sm"
              />
              <button
                type="button"
                onClick={() =>
                  void saveCompanion({ ...companion, label: companionName.trim() || "DeskPilot" })
                }
                className="min-h-[44px] rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
              >
                {t("saveName")}
              </button>
            </div>
          </div>

          <div>
            <label htmlFor="companion-corner-select" className="dp-kicker block">
              {t("safetyOrbCorner")}
            </label>
            <select
              id="companion-corner-select"
              value={companion.corner}
              onChange={(e) =>
                void saveCompanion({ ...companion, corner: e.target.value as CompanionCorner })
              }
              className="dp-input mt-1.5 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
            >
              <option value="bottom-right">{t("cornerBR")}</option>
              <option value="bottom-left">{t("cornerBL")}</option>
              <option value="top-right">{t("cornerTR")}</option>
              <option value="top-left">{t("cornerTL")}</option>
            </select>
          </div>

          {/* Color Swatches with visible text labels */}
          <div className="md:col-span-2" role="group" aria-labelledby={colorGroupId}>
            <span id={colorGroupId} className="dp-kicker block">
              {t("safetyOrbColor")}
            </span>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {themeSwatches.map((sw) => (
                <button
                  key={sw.id}
                  type="button"
                  aria-pressed={companion.theme === sw.id}
                  onClick={() => void saveCompanion({ ...companion, theme: sw.id })}
                  className={`inline-flex min-h-[44px] items-center gap-2 rounded-[2px] border px-3 py-2 text-xs font-bold cursor-pointer ${
                    companion.theme === sw.id
                      ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)] text-[var(--text-primary)]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]"
                  }`}
                >
                  <span className={`h-3 w-3 rounded-[2px] ${sw.dot}`} aria-hidden="true" />
                  <span>{sw.label}</span>
                </button>
              ))}
            </div>
          </div>

          {/* Size & Opacity */}
          <div>
            <label htmlFor="companion-size-range" className="dp-kicker block">
              {t("safetyOrbSize")} ({companion.size}px)
            </label>
            <input
              id="companion-size-range"
              type="range"
              min={44}
              max={72}
              step={2}
              value={companion.size}
              onChange={(e) =>
                void saveCompanion({ ...companion, size: Number(e.target.value) })
              }
              className="mt-1 min-h-[44px] w-full accent-[var(--accent)]"
            />
          </div>

          <div>
            <label htmlFor="companion-opacity-range" className="dp-kicker block">
              {t("safetyOrbOpacity")} ({Math.round(companion.opacity * 100)}%)
            </label>
            <input
              id="companion-opacity-range"
              type="range"
              min={0.4}
              max={1}
              step={0.01}
              value={companion.opacity}
              onChange={(e) =>
                void saveCompanion({ ...companion, opacity: Number(e.target.value) })
              }
              className="mt-1 min-h-[44px] w-full accent-[var(--accent)]"
            />
          </div>
        </div>

        {/* Toggles + Avatar + Test Highlight */}
        <div className="flex flex-wrap items-center gap-4 pt-1">
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-[var(--text-primary)]">
            <input
              type="checkbox"
              checked={companion.show_ghost_cursor}
              onChange={(e) =>
                void saveCompanion({ ...companion, show_ghost_cursor: e.target.checked })
              }
              className="h-5 w-5 accent-[var(--accent)]"
            />
            {t("safetyGhostCursor")}
          </label>
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-[var(--text-primary)]">
            <input
              type="checkbox"
              checked={companion.show_keycap_hud}
              onChange={(e) =>
                void saveCompanion({ ...companion, show_keycap_hud: e.target.checked })
              }
              className="h-5 w-5 accent-[var(--accent)]"
            />
            {t("safetyKeycapHud")}
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 border-t border-[var(--border-subtle)] pt-4">
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)]">
            <Upload className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <span>{companion.avatar_path ? t("safetyChangeAvatar") : t("safetyUploadAvatar")}</span>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={handleAvatarUpload}
              className="sr-only"
            />
          </label>
          {companion.avatar_path && (
            <button
              type="button"
              onClick={() => void handleAvatarClear()}
              className="min-h-[44px] rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
            >
              {t("safetyResetAvatar")}
            </button>
          )}
          <button
            type="button"
            onClick={() => void testOverlay()}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-[2px] border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
          >
            <Sparkles className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            {t("safetyTestHighlight")}
          </button>
          <button
            type="button"
            onClick={() => void api.clearOverlay().catch(showError)}
            className="min-h-[44px] rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-secondary)] cursor-pointer"
          >
            {t("safetyClearOverlays")}
          </button>
        </div>

        <div className="dp-elevated flex flex-wrap items-center gap-4 rounded-none px-4 py-2.5 font-mono text-xs text-[var(--text-secondary)]">
          <span className="font-bold uppercase text-[var(--text-primary)]">{t("safetyOrbLegend")}</span>
          <span>{t("legendWhite")}</span>
          <span>{t("legendYellow")}</span>
          <span>{t("legendRed")}</span>
        </div>
      </section>

      {/* Privacy Shield */}
      <section
        aria-labelledby="privacy-heading"
        className="dp-surface space-y-4 rounded-none p-5 sm:p-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
          <div>
            <h2
              id="privacy-heading"
              className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]"
            >
              <Lock className="h-5 w-5 text-[var(--warn)]" aria-hidden="true" />
              {t("safetyPrivacyTitle")}
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("safetyPrivacyDesc")}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void applyPresetPack("passwords")}
              className="min-h-[44px] rounded-[2px] border border-[var(--warn-border)] bg-[var(--warn-soft)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--warn-text)] cursor-pointer"
            >
              {t("presetPasswords")}
            </button>
            <button
              type="button"
              onClick={() => void applyPresetPack("banking")}
              className="min-h-[44px] rounded-[2px] border border-[var(--warn-border)] bg-[var(--warn-soft)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--warn-text)] cursor-pointer"
            >
              {t("presetBanking")}
            </button>
            <button
              type="button"
              onClick={() => void applyPresetPack("private")}
              className="min-h-[44px] rounded-[2px] border border-[var(--warn-border)] bg-[var(--warn-soft)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--warn-text)] cursor-pointer"
            >
              {t("presetPrivate")}
            </button>
          </div>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <form onSubmit={handleAddApp}>
              <label htmlFor="blocked-app-input" className="dp-kicker mb-1.5 block">
                {t("blockedAppsLabel")}
              </label>
              <div className="flex gap-2">
                <input
                  id="blocked-app-input"
                  value={newApp}
                  onChange={(e) => setNewApp(e.target.value)}
                  placeholder={t("blockedAppsPlaceholder")}
                  className="dp-input min-h-[44px] flex-1 rounded-[2px] px-3 py-2 text-sm"
                />
                <button
                  type="submit"
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] bg-[var(--accent)] px-3.5 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  {t("addButton")}
                </button>
              </div>
            </form>
            <div className="mt-2.5 flex flex-wrap gap-2">
              {apps.map((app) => (
                <span
                  key={app}
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] pl-3 pr-1 font-mono text-xs text-[var(--text-primary)]"
                >
                  <span>{app}</span>
                  <button
                    type="button"
                    aria-label={`${t("removePrefix")} ${app}`}
                    onClick={() => {
                      const next = apps.filter((a) => a !== app);
                      setApps(next);
                      void saveBlacklistAndThresholds(next, patterns);
                    }}
                    className="inline-flex h-11 w-11 items-center justify-center rounded-[2px] text-[var(--text-muted)] hover:text-[var(--danger-icon)] cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                  </button>
                </span>
              ))}
            </div>
          </div>

          <div>
            <form onSubmit={handleAddPattern}>
              <label htmlFor="blocked-pattern-input" className="dp-kicker mb-1.5 block">
                {t("blockedPatternsLabel")}
              </label>
              <div className="flex gap-2">
                <input
                  id="blocked-pattern-input"
                  value={newPattern}
                  onChange={(e) => setNewPattern(e.target.value)}
                  placeholder={t("blockedPatternsPlaceholder")}
                  className="dp-input min-h-[44px] flex-1 rounded-[2px] px-3 py-2 font-mono text-sm"
                />
                <button
                  type="submit"
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] bg-[var(--accent)] px-3.5 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  {t("addButton")}
                </button>
              </div>
            </form>
            <div className="mt-2.5 flex flex-wrap gap-2">
              {patterns.map((pat) => (
                <span
                  key={pat}
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] pl-3 pr-1 font-mono text-xs text-[var(--text-primary)]"
                >
                  <span>{pat}</span>
                  <button
                    type="button"
                    aria-label={`${t("removePrefix")} ${pat}`}
                    onClick={() => {
                      const next = patterns.filter((p) => p !== pat);
                      setPatterns(next);
                      void saveBlacklistAndThresholds(apps, next);
                    }}
                    className="inline-flex h-11 w-11 items-center justify-center rounded-[2px] text-[var(--text-muted)] hover:text-[var(--danger-icon)] cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                  </button>
                </span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Collapsible Advanced Safety & Overlay Tests */}
      <section className="dp-surface rounded-none p-5 sm:p-6">
        <button
          type="button"
          aria-expanded={showAdvanced}
          onClick={() => setShowAdvanced((s) => !s)}
          className="flex min-h-[44px] w-full items-center justify-between text-left text-xs font-bold uppercase tracking-wider text-[var(--text-primary)] cursor-pointer"
        >
          <span>{t("safetyAdvancedToggle")}</span>
          {showAdvanced ? (
            <ChevronUp className="h-5 w-5" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-5 w-5" aria-hidden="true" />
          )}
        </button>

        {showAdvanced && (
          <div className="mt-4 space-y-4 border-t border-[var(--border-subtle)] pt-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="esc-window-input" className="dp-kicker block">
                  {t("doubleEscLabel")}
                </label>
                <input
                  id="esc-window-input"
                  type="number"
                  value={escWindow}
                  onChange={(e) => setEscWindow(Number(e.target.value) || 450)}
                  className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                />
              </div>
              <div>
                <label htmlFor="mouse-override-input" className="dp-kicker block">
                  {t("mouseOverrideLabel")}
                </label>
                <input
                  id="mouse-override-input"
                  type="number"
                  value={mousePx}
                  onChange={(e) => setMousePx(Number(e.target.value) || 120)}
                  className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                />
              </div>
            </div>

            <p className="text-xs text-[var(--text-secondary)]">{t("hotkeyHelp")}</p>

            <div className="flex flex-wrap items-center gap-2">
              <span className="dp-kicker">{t("previewMoodLabel")}</span>
              {moodOptions.map((mood) => (
                <button
                  key={mood.id}
                  type="button"
                  onClick={() =>
                    void api
                      .previewCompanionMood(
                        mood.id,
                        t("moodPreviewPrefix", { mood: mood.label })
                      )
                      .catch(showError)
                  }
                  className="min-h-[44px] rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-1.5 text-xs font-bold text-[var(--text-primary)] cursor-pointer"
                >
                  {mood.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void testCursorDemo()}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
              >
                <MousePointer className="h-4 w-4 text-[var(--info)]" aria-hidden="true" />
                {t("testGhostCursor")}
              </button>
              <button
                type="button"
                onClick={() => void testWhiteboard()}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
              >
                <PenTool className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                {t("testWhiteboard")}
              </button>
              <button
                type="button"
                onClick={() => void saveBlacklistAndThresholds()}
                className="min-h-[44px] rounded-[2px] bg-[var(--accent)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
              >
                {t("saveSafetyRules")}
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
