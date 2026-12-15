import { useEffect, useState, type ChangeEvent } from "react";
import { Bot, Eye, Lock, MousePointer, PenTool, Plus, Shield, Sparkles, Trash2, Upload, Zap } from "lucide-react";
import { api } from "../api/client";
import type {
  CompanionConfig,
  CompanionCorner,
  CompanionMood,
  CompanionTheme,
  DeskPilotConfig,
  SafetyMode,
} from "../types/deskpilot";

const THEME_SWATCHES: { id: CompanionTheme; label: string; dot: string }[] = [
  { id: "cyan", label: "Cyan", dot: "bg-cyan-400" },
  { id: "violet", label: "Violet", dot: "bg-violet-400" },
  { id: "emerald", label: "Emerald", dot: "bg-emerald-400" },
  { id: "amber", label: "Amber", dot: "bg-amber-400" },
  { id: "rose", label: "Rose", dot: "bg-rose-400" },
];

interface SafetyControlsProps {
  config: DeskPilotConfig;
  onConfigSaved: (cfg: DeskPilotConfig) => void;
  onModeChange: (mode: SafetyMode) => void;
}

const PRESET_PACKS: Record<string, { apps: string[]; patterns: string[] }> = {
  "Password Managers": {
    apps: ["1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane", "credentialui"],
    patterns: ["(?i)password", "(?i)1password", "(?i)bitwarden"],
  },
  "Banking & Finance": {
    apps: [],
    patterns: ["(?i)bank(ing)?", "(?i)wallet|seed phrase", "(?i)revolut|paypal|stripe"],
  },
  "Private Browsing": {
    apps: [],
    patterns: ["(?i)private browsing", "(?i)incognito", "(?i)inprivate"],
  },
};

export function SafetyControls({ config, onConfigSaved, onModeChange }: SafetyControlsProps) {
  const [apps, setApps] = useState<string[]>(config.safety.blacklist_apps);
  const [patterns, setPatterns] = useState<string[]>(config.safety.blacklist_title_patterns);
  const [newApp, setNewApp] = useState("");
  const [newPattern, setNewPattern] = useState("");
  const [companion, setCompanion] = useState<CompanionConfig>(config.companion);
  const [companionName, setCompanionName] = useState(config.companion.label);
  const [escWindow, setEscWindow] = useState(config.safety.double_esc_window_ms);
  const [mousePx, setMousePx] = useState(config.safety.mouse_override_px);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setApps(config.safety.blacklist_apps);
    setPatterns(config.safety.blacklist_title_patterns);
    setCompanion(config.companion);
    setCompanionName(config.companion.label);
    setEscWindow(config.safety.double_esc_window_ms);
    setMousePx(config.safety.mouse_override_px);
  }, [config]);

  const saveBlacklistAndThresholds = async (nextApps = apps, nextPatterns = patterns) => {
    const updated: DeskPilotConfig = {
      ...config,
      safety: {
        ...config.safety,
        blacklist_apps: nextApps,
        blacklist_title_patterns: nextPatterns,
        double_esc_window_ms: escWindow,
        mouse_override_px: mousePx,
      },
    };
    const saved = await api.saveConfig(updated);
    onConfigSaved(saved);
    setNotice("Safety rules saved.");
  };

  const saveCompanion = async (next: CompanionConfig) => {
    setCompanion(next);
    await api.updateCompanionConfig(next);
    onConfigSaved({ ...config, companion: next });
    setNotice("Companion settings updated.");
  };

  const applyPresetPack = async (packName: string) => {
    const pack = PRESET_PACKS[packName];
    if (!pack) return;
    const mergedApps = Array.from(new Set([...apps, ...pack.apps]));
    const mergedPatterns = Array.from(new Set([...patterns, ...pack.patterns]));
    setApps(mergedApps);
    setPatterns(mergedPatterns);
    await saveBlacklistAndThresholds(mergedApps, mergedPatterns);
  };

  const testOverlay = async () => {
    await api.showOverlay({
      label: "DeskPilot Overlay Active!",
      x: 180,
      y: 140,
      width: 260,
      height: 70,
      style: "arrow",
      color: "#10b981",
      duration_ms: 4000,
    });
    setNotice("Sent test highlight to screen overlay.");
  };

  const testWhiteboard = async () => {
    await api.annotateScreen({
      coord_space: "norm1000",
      clear_existing: true,
      items: [
        { style: "spotlight", x: 350, y: 220, width: 300, height: 150, label: "Spotlight Target", color: "#22d3ee", duration_ms: 5500 },
        { style: "circle", x: 210, y: 420, width: 120, height: 120, label: "Circled Area", color: "#f59e0b", duration_ms: 5500 },
        { style: "highlight", x: 160, y: 600, width: 280, height: 42, label: "Highlighter", color: "#fde047", duration_ms: 5500 },
        { style: "arrow", x: 500, y: 295, arrow_from: [700, 440], label: "Look here", color: "#34d399", duration_ms: 5500 },
        { style: "note", x: 660, y: 450, title: companion.label || "DeskPilot", label: "AR Whiteboard active — floating note & drawings work over any window!", color: "#a855f7", duration_ms: 5500 },
      ],
    });
    setNotice("Rendered AR Whiteboard showcase on screen.");
  };

  const testCursorDemo = async () => {
    await api.demoCursor();
    setNotice("Triggered Ghost Cursor & Keycap HUD demo.");
  };

  const handleAvatarUpload = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const result = typeof reader.result === "string" ? reader.result : "";
      if (!result) return;
      const res = await api.uploadCompanionAvatar(file.name, result);
      setCompanion(res.config);
      onConfigSaved({ ...config, companion: res.config });
      setNotice("Updated custom Companion avatar image.");
    };
    reader.readAsDataURL(file);
  };

  const handleAvatarClear = async () => {
    const res = await api.clearCompanionAvatar();
    setCompanion(res.config);
    onConfigSaved({ ...config, companion: res.config });
    setNotice("Restored procedural Glass Orb.");
  };

  return (
    <div className="space-y-4">
      {/* Mode Cards */}
      <div className="grid gap-4 md:grid-cols-2">
        <button
          onClick={() => onModeChange("guide")}
          className={`rounded-xl border p-4 text-left transition cursor-pointer ${
            config.safety.mode === "guide"
              ? "border-emerald-500/60 bg-emerald-500/10"
              : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
          }`}
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-emerald-300">
            <Shield className="h-4 w-4" />
            Guide Mode (Overlay Only — Safest)
          </div>
          <p className="mt-1.5 text-xs text-slate-300">
            External LLMs can inspect non-blacklisted UI trees and draw visual highlights/arrows on screen,
            while all autonomous mouse and keyboard execution is strictly blocked.
          </p>
        </button>

        <button
          onClick={() => onModeChange("act")}
          className={`rounded-xl border p-4 text-left transition cursor-pointer ${
            config.safety.mode === "act"
              ? "border-sky-500/60 bg-sky-500/10"
              : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
          }`}
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-sky-300">
            <Zap className="h-4 w-4" />
            Act Mode (Verified Autonomous Control)
          </div>
          <p className="mt-1.5 text-xs text-slate-300">
            Permits verified mouse/keyboard actions with pre-action preview, post-action diff verification,
            double-Esc / Ctrl+Alt+K kill-switch, and user mouse-override guard.
          </p>
        </button>
      </div>

      {/* Ambient Companion Pet Studio + Overlay Tester */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-medium text-white">
              <Bot className="h-4 w-4 text-cyan-400" />
              Ambient Desktop Companion ("Pet")
            </div>
            <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
              <input
                type="checkbox"
                checked={companion.enabled}
                onChange={(e) => void saveCompanion({ ...companion, enabled: e.target.checked })}
                className="accent-cyan-400"
              />
              Visible on Desktop
            </label>
          </div>
          <p className="text-xs text-slate-400">
            A subtle, always-on-top draggable desktop orb that reacts live to daemon activity. Drag to move,
            double-click for Emergency Stop, right-click for quick menu.
          </p>

          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs text-slate-300">
              Companion Name
              <div className="mt-1 flex gap-1.5">
                <input
                  value={companionName}
                  maxLength={24}
                  onChange={(e) => setCompanionName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      void saveCompanion({ ...companion, label: companionName.trim() || "DeskPilot" });
                    }
                  }}
                  onBlur={() => {
                    const clean = companionName.trim() || "DeskPilot";
                    if (clean !== companion.label) {
                      void saveCompanion({ ...companion, label: clean });
                    }
                  }}
                  placeholder="DeskPilot"
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                />
                <button
                  onClick={() =>
                    void saveCompanion({ ...companion, label: companionName.trim() || "DeskPilot" })
                  }
                  className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-[11px] text-slate-200 hover:bg-slate-700 cursor-pointer"
                >
                  Save
                </button>
              </div>
            </label>

            <div className="block text-xs text-slate-300">
              Theme Color
              <div className="mt-1.5 flex items-center gap-2">
                {THEME_SWATCHES.map((sw) => (
                  <button
                    key={sw.id}
                    type="button"
                    title={sw.label}
                    onClick={() => void saveCompanion({ ...companion, theme: sw.id })}
                    className={`h-6 w-6 rounded-full ${sw.dot} cursor-pointer transition ${
                      companion.theme === sw.id
                        ? "ring-2 ring-white ring-offset-2 ring-offset-slate-900 scale-110"
                        : "opacity-65 hover:opacity-100"
                    }`}
                  />
                ))}
              </div>
            </div>

            <label className="block text-xs text-slate-300">
              Screen Corner
              <select
                value={companion.corner}
                onChange={(e) =>
                  void saveCompanion({ ...companion, corner: e.target.value as CompanionCorner })
                }
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
              >
                <option value="bottom-right">Bottom Right</option>
                <option value="bottom-left">Bottom Left</option>
                <option value="top-right">Top Right</option>
                <option value="top-left">Top Left</option>
              </select>
            </label>

            <label className="block text-xs text-slate-300">
              Orb Size ({companion.size}px)
              <input
                type="range"
                min={44}
                max={72}
                step={2}
                value={companion.size}
                onChange={(e) =>
                  void saveCompanion({ ...companion, size: Number(e.target.value) })
                }
                className="mt-2 w-full accent-cyan-400"
              />
            </label>

            <label className="block text-xs text-slate-300">
              Opacity ({Math.round(companion.opacity * 100)}%)
              <input
                type="range"
                min={0.4}
                max={1}
                step={0.05}
                value={companion.opacity}
                onChange={(e) =>
                  void saveCompanion({ ...companion, opacity: Number(e.target.value) })
                }
                className="mt-2 w-full accent-cyan-400"
              />
            </label>

            <div className="flex flex-col justify-end gap-1.5 text-xs text-slate-300">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={companion.show_ghost_cursor}
                  onChange={(e) =>
                    void saveCompanion({ ...companion, show_ghost_cursor: e.target.checked })
                  }
                  className="accent-cyan-400"
                />
                Show AI Ghost Cursor
              </label>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={companion.show_keycap_hud}
                  onChange={(e) =>
                    void saveCompanion({ ...companion, show_keycap_hud: e.target.checked })
                  }
                  className="accent-cyan-400"
                />
                Show Live Keycap HUD
              </label>
            </div>
          </div>

          {/* Custom PNG Mascot / Avatar Upload */}
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2 text-xs">
            <label className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-slate-200 hover:border-cyan-400 cursor-pointer">
              <Upload className="h-3.5 w-3.5 text-cyan-400" />
              {companion.avatar_path ? "Change Avatar Image" : "Upload Custom Avatar PNG"}
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp"
                onChange={handleAvatarUpload}
                className="hidden"
              />
            </label>
            {companion.avatar_path ? (
              <button
                onClick={() => void handleAvatarClear()}
                className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-300 hover:text-white cursor-pointer"
              >
                Reset to Glass Orb
              </button>
            ) : (
              <span className="text-[11px] text-slate-400">Using animated procedural Glass Orb</span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <span className="text-[11px] text-slate-400">Preview Mood:</span>
            {(["idle", "scanning", "thinking", "guiding", "acting", "blocked"] as CompanionMood[]).map((mood) => (
              <button
                key={mood}
                onClick={() => void api.previewCompanionMood(mood, `Preview: ${mood}`)}
                className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] capitalize text-slate-200 hover:border-cyan-400 cursor-pointer"
              >
                {mood}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-800/80 bg-slate-950/60 px-3 py-2 text-[11px] text-slate-300">
            <span className="font-semibold text-slate-400">Orb Eyes Legend:</span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-white" />
              White = Guide Mode
            </span>
            <span className="inline-flex items-center gap-1.5 text-yellow-300">
              <span className="h-2 w-2 rounded-full bg-yellow-300 shadow-[0_0_6px_#fde047]" />
              Golden Yellow = Act Mode
            </span>
            <span className="inline-flex items-center gap-1.5 text-red-400">
              <span className="h-2 w-2 rounded-full bg-red-400" />
              Red X = Emergency Stop
            </span>
          </div>
        </div>

        {/* Overlay & Kill-Switch Hardware Guard */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <div className="flex items-center gap-2 text-sm font-medium text-white">
            <Eye className="h-4 w-4 text-emerald-400" />
            Click-Through Overlay & Hardware Kill-Switch
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => void testOverlay()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500/20 px-3 py-1.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/40 hover:bg-emerald-500/30 cursor-pointer"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Test Screen Highlight
            </button>
            <button
              onClick={() => void testCursorDemo()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-500/20 px-3 py-1.5 text-xs font-medium text-sky-300 ring-1 ring-sky-500/40 hover:bg-sky-500/30 cursor-pointer"
            >
              <MousePointer className="h-3.5 w-3.5" />
              Test Ghost Cursor
            </button>
            <button
              onClick={() => void testWhiteboard()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-500/20 px-3 py-1.5 text-xs font-medium text-violet-300 ring-1 ring-violet-500/40 hover:bg-violet-500/30 cursor-pointer"
            >
              <PenTool className="h-3.5 w-3.5" />
              Test AR Whiteboard
            </button>
            <button
              onClick={() => void api.clearOverlay()}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:text-white cursor-pointer"
            >
              Clear Overlays
            </button>
          </div>

          <div className="grid grid-cols-2 gap-3 pt-1">
            <label className="block text-xs text-slate-300">
              Double-Esc Window (ms)
              <input
                type="number"
                value={escWindow}
                onChange={(e) => setEscWindow(Number(e.target.value) || 450)}
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 font-mono text-xs text-white"
              />
            </label>
            <label className="block text-xs text-slate-300">
              Mouse Override Distance (px)
              <input
                type="number"
                value={mousePx}
                onChange={(e) => setMousePx(Number(e.target.value) || 120)}
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 font-mono text-xs text-white"
              />
            </label>
          </div>
          <p className="text-[11px] text-slate-400">
            Hotkeys: press <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono">Esc</kbd> twice or{" "}
            <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono">Ctrl+Alt+K</kbd> anytime to freeze automation.
          </p>
        </div>
      </div>

      {/* Blacklist Manager */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-medium text-white">
            <Lock className="h-4 w-4 text-amber-400" />
            Application & Window Blacklist (Redacts Perception & Blocks Actions)
          </div>
          <div className="flex flex-wrap gap-1.5">
            {Object.keys(PRESET_PACKS).map((name) => (
              <button
                key={name}
                onClick={() => void applyPresetPack(name)}
                className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-200 hover:bg-amber-500/20 cursor-pointer"
              >
                + {name}
              </button>
            ))}
          </div>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <div className="mb-1.5 text-xs font-medium text-slate-300">Blocked Process Tokens</div>
            <div className="flex gap-1.5">
              <input
                value={newApp}
                onChange={(e) => setNewApp(e.target.value)}
                placeholder="e.g. keepass"
                className="flex-1 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
              />
              <button
                onClick={() => {
                  if (!newApp.trim()) return;
                  const next = Array.from(new Set([...apps, newApp.trim()]));
                  setApps(next);
                  setNewApp("");
                  void saveBlacklistAndThresholds(next, patterns);
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs text-white hover:bg-slate-700 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {apps.map((app) => (
                <span
                  key={app}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-[11px] text-slate-200"
                >
                  {app}
                  <button
                    onClick={() => {
                      const next = apps.filter((a) => a !== app);
                      setApps(next);
                      void saveBlacklistAndThresholds(next, patterns);
                    }}
                    className="text-slate-500 hover:text-red-400 cursor-pointer"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          </div>

          <div>
            <div className="mb-1.5 text-xs font-medium text-slate-300">Blocked Window Title Regexes</div>
            <div className="flex gap-1.5">
              <input
                value={newPattern}
                onChange={(e) => setNewPattern(e.target.value)}
                placeholder="e.g. (?i)banking"
                className="flex-1 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white"
              />
              <button
                onClick={() => {
                  if (!newPattern.trim()) return;
                  const next = Array.from(new Set([...patterns, newPattern.trim()]));
                  setPatterns(next);
                  setNewPattern("");
                  void saveBlacklistAndThresholds(apps, next);
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs text-white hover:bg-slate-700 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {patterns.map((pat) => (
                <span
                  key={pat}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 font-mono text-[11px] text-slate-200"
                >
                  {pat}
                  <button
                    onClick={() => {
                      const next = patterns.filter((p) => p !== pat);
                      setPatterns(next);
                      void saveBlacklistAndThresholds(apps, next);
                    }}
                    className="text-slate-500 hover:text-red-400 cursor-pointer"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between pt-2">
          <button
            onClick={() => void saveBlacklistAndThresholds()}
            className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 cursor-pointer"
          >
            Save Safety Rules
          </button>
          {notice && <span className="text-xs text-emerald-300">{notice}</span>}
        </div>
      </div>
    </div>
  );
}
