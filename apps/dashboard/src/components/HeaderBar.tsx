import { Bot, Eye, HelpCircle, OctagonAlert, RotateCcw, Shield, Zap } from "lucide-react";
import type { CompanionState, PlatformCapabilities, SafetyMode, SafetySnapshot } from "../types/deskpilot";

interface HeaderBarProps {
  wsConnected: boolean;
  capabilities: PlatformCapabilities | null;
  safety: SafetySnapshot | null;
  companion: CompanionState | null;
  showGuide: boolean;
  onToggleGuide: () => void;
  onModeChange: (mode: SafetyMode) => void;
  onToggleCompanion: (enabled: boolean) => void;
  onKillSwitch: () => void;
  onResetKillSwitch: () => void;
}

export function HeaderBar({
  wsConnected,
  capabilities,
  safety,
  companion,
  showGuide,
  onToggleGuide,
  onModeChange,
  onToggleCompanion,
  onKillSwitch,
  onResetKillSwitch,
}: HeaderBarProps) {
  const mode = safety?.mode ?? "guide";
  const killed = safety?.killed ?? false;
  const companionEnabled = companion?.enabled ?? true;

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-500/20 to-cyan-500/20 ring-1 ring-emerald-500/40">
            <Eye className="h-5 w-5 text-emerald-400" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-semibold tracking-tight text-white">DeskPilot</h1>
              <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                {capabilities?.platform_name ?? "connecting"}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  wsConnected
                    ? "bg-emerald-500/10 text-emerald-300 ring-1 ring-emerald-500/30"
                    : "bg-amber-500/10 text-amber-300 ring-1 ring-amber-500/30"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    wsConnected ? "animate-pulse bg-emerald-400" : "bg-amber-400"
                  }`}
                />
                {wsConnected ? "Daemon Live" : "Reconnecting"}
              </span>
            </div>
            <p className="text-xs text-slate-400">
              {capabilities?.os_display ?? "Local Hybrid Perception & MCP Cockpit"}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Quick-Start Guide toggle */}
          <button
            onClick={onToggleGuide}
            title="Show or hide the Quick-Start Setup Guide"
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition cursor-pointer ${
              showGuide
                ? "bg-slate-800 text-cyan-200 ring-1 ring-cyan-500/40"
                : "bg-slate-900 text-slate-400 ring-1 ring-slate-700 hover:text-slate-200"
            }`}
          >
            <HelpCircle className="h-3.5 w-3.5" />
            Setup Guide
          </button>

          {/* Ambient Companion Pet quick toggle */}
          <button
            onClick={() => onToggleCompanion(!companionEnabled)}
            title="Toggle always-visible Ambient Desktop Companion Pet"
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
              companionEnabled
                ? "bg-cyan-500/15 text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/25"
                : "bg-slate-900 text-slate-400 ring-1 ring-slate-700 hover:text-slate-200"
            }`}
          >
            <Bot className="h-3.5 w-3.5" />
            Companion {companionEnabled ? "ON" : "OFF"}
          </button>

          {/* Segmented Guide vs Act Mode */}
          <div className="inline-flex rounded-lg bg-slate-900 p-0.5 ring-1 ring-slate-800">
            <button
              onClick={() => onModeChange("guide")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                mode === "guide"
                  ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Shield className="h-3.5 w-3.5" />
              Guide Mode
            </button>
            <button
              onClick={() => onModeChange("act")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                mode === "act"
                  ? "bg-sky-500/20 text-sky-300 ring-1 ring-sky-500/40"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Zap className="h-3.5 w-3.5" />
              Act Mode
            </button>
          </div>

          {/* Emergency Kill-Switch */}
          {killed ? (
            <button
              onClick={onResetKillSwitch}
              className="inline-flex items-center gap-1.5 rounded-lg bg-red-500 px-3.5 py-1.5 text-xs font-semibold text-white shadow-lg shadow-red-500/30 animate-pulse hover:bg-red-400 cursor-pointer"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              KILL-SWITCH ACTIVE — Reset
            </button>
          ) : (
            <button
              onClick={onKillSwitch}
              title="Emergency Stop (also Double-Esc or Ctrl+Alt+K)"
              className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-1.5 text-xs font-semibold text-red-300 transition hover:bg-red-500/25 cursor-pointer"
            >
              <OctagonAlert className="h-3.5 w-3.5" />
              Emergency Stop
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
