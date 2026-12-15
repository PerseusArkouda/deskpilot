import { useEffect, useState, type KeyboardEvent } from "react";
import { Cpu, Eye, Mic, Plug, ScrollText } from "lucide-react";
import { useAccessibility } from "../contexts/AccessibilityContext";
import { AuditLog } from "./AuditLog";
import { McpHub } from "./McpHub";
import { PerceptionInspector } from "./PerceptionInspector";
import { VlmSettings } from "./VlmSettings";
import { VoiceSettings } from "./VoiceSettings";
import type {
  AuditEntry,
  DeskPilotConfig,
  SafetyMode,
  VoiceStatus,
} from "../types/deskpilot";

export type SettingsSubTab = "voice" | "vision" | "inspector" | "audit" | "mcp";

interface SettingsHubProps {
  config: DeskPilotConfig;
  safetyMode: SafetyMode;
  auditEntries: AuditEntry[];
  initialSubTab?: SettingsSubTab;
  onConfigSaved: (cfg: DeskPilotConfig) => void;
  onVoiceStatus: (status: VoiceStatus) => void;
  onClearAudit: () => void;
  onOpenWizard: () => void;
}

export function SettingsHub({
  config,
  safetyMode,
  auditEntries,
  initialSubTab = "voice",
  onConfigSaved,
  onVoiceStatus,
  onClearAudit,
  onOpenWizard,
}: SettingsHubProps) {
  const { t } = useAccessibility();
  const [subTab, setSubTab] = useState<SettingsSubTab>(initialSubTab);

  useEffect(() => {
    setSubTab(initialSubTab);
  }, [initialSubTab]);

  const subTabs: { id: SettingsSubTab; label: string; icon: typeof Mic }[] = [
    { id: "voice", label: t("subTabVoice"), icon: Mic },
    { id: "vision", label: t("subTabVision"), icon: Cpu },
    { id: "inspector", label: t("subTabInspector"), icon: Eye },
    { id: "audit", label: t("subTabAudit"), icon: ScrollText },
    { id: "mcp", label: t("subTabMcp"), icon: Plug },
  ];

  const handleKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const idx = subTabs.findIndex((s) => s.id === subTab);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = subTabs[(idx + 1) % subTabs.length];
      setSubTab(next.id);
      document.getElementById(`settings-tab-${next.id}`)?.focus();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = subTabs[(idx - 1 + subTabs.length) % subTabs.length];
      setSubTab(prev.id);
      document.getElementById(`settings-tab-${prev.id}`)?.focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      setSubTab(subTabs[0].id);
      document.getElementById(`settings-tab-${subTabs[0].id}`)?.focus();
    } else if (e.key === "End") {
      e.preventDefault();
      const last = subTabs[subTabs.length - 1];
      setSubTab(last.id);
      document.getElementById(`settings-tab-${last.id}`)?.focus();
    }
  };

  return (
    <div className="space-y-5">
      <h1 className="font-display text-3xl font-bold text-[var(--text-primary)]">
        {t("tabSettings")}
      </h1>

      <div className="dp-surface rounded-none p-4 sm:p-6">
        <div
          role="tablist"
          aria-label={t("settingsSubTabsLabel")}
          onKeyDown={handleKeyDown}
          className="mb-6 flex flex-wrap gap-1 border-b border-[var(--border-subtle)] sm:gap-5"
        >
          {subTabs.map(({ id, label, icon: Icon }) => {
            const active = subTab === id;
            return (
              <button
                key={id}
                id={`settings-tab-${id}`}
                role="tab"
                type="button"
                aria-selected={active}
                aria-controls={`settings-panel-${id}`}
                tabIndex={active ? 0 : -1}
                onClick={() => setSubTab(id)}
                className={`inline-flex min-h-[44px] items-center gap-2 border-b-2 px-3 py-2 text-xs font-bold uppercase tracking-wide transition cursor-pointer ${
                  active
                    ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
                    : "border-transparent text-[var(--text-muted)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Icon
                  className={`h-4 w-4 shrink-0 ${active ? "text-[var(--accent)]" : ""}`}
                  aria-hidden="true"
                />
                <span>{label}</span>
              </button>
            );
          })}
        </div>

        <div
          id={`settings-panel-${subTab}`}
          role="tabpanel"
          aria-labelledby={`settings-tab-${subTab}`}
          tabIndex={0}
        >
          {subTab === "voice" && (
            <VoiceSettings
              config={config}
              onConfigSaved={onConfigSaved}
              onVoiceStatus={onVoiceStatus}
              onOpenWizard={onOpenWizard}
            />
          )}
          {subTab === "vision" && (
            <VlmSettings config={config} onConfigSaved={onConfigSaved} />
          )}
          {subTab === "inspector" && <PerceptionInspector safetyMode={safetyMode} />}
          {subTab === "audit" && (
            <AuditLog entries={auditEntries} onClear={onClearAudit} />
          )}
          {subTab === "mcp" && <McpHub />}
        </div>
      </div>
    </div>
  );
}
