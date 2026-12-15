import { Fragment, useState } from "react";
import { ChevronDown, ChevronUp, Download, ScrollText, Trash2 } from "lucide-react";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type { AuditEntry } from "../types/deskpilot";

interface AuditLogProps {
  entries: AuditEntry[];
  onClear: () => void;
}

export function AuditLog({ entries, onClear }: AuditLogProps) {
  const { locale, t } = useAccessibility();
  const [catFilter, setCatFilter] = useState("all");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const filtered = entries.filter((e) => (catFilter === "all" ? true : e.category === catFilter));

  const categoryLabels: Record<string, string> = {
    all: t("auditFilterAll"),
    perception: t("auditCatPerception"),
    overlay: t("auditCatOverlay"),
    action: t("auditCatAction"),
    safety: t("auditCatSafety"),
    vlm: t("auditCatVlm"),
    system: t("auditCatSystem"),
  };

  const exportJson = () => {
    const blob = new Blob([JSON.stringify(filtered, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `deskpilot-audit-${new Date().toISOString().slice(0, 19)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]">
            <ScrollText className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
            {t("auditTitle")} ({filtered.length})
          </h2>
          <p className="text-sm text-[var(--text-secondary)]">{t("auditDesc")}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={exportJson}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            {t("auditExport")}
          </button>
          <button
            type="button"
            onClick={onClear}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--danger-border)] bg-[var(--danger-soft)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--danger-text)] cursor-pointer"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            {t("auditClear")}
          </button>
        </div>
      </div>

      <div role="group" aria-label={t("auditColCategory")} className="flex flex-wrap gap-1.5">
        {["all", "perception", "overlay", "action", "safety", "vlm", "system"].map((c) => (
          <button
            key={c}
            type="button"
            aria-pressed={catFilter === c}
            onClick={() => setCatFilter(c)}
            className={`min-h-[44px] rounded-[2px] border px-3 py-1.5 text-xs font-bold uppercase tracking-wide cursor-pointer ${
              catFilter === c
                ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]"
            }`}
          >
            {categoryLabels[c] ?? c}
          </button>
        ))}
      </div>

      <div className="max-h-[520px] overflow-auto rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <table className="w-full table-fixed text-left text-xs md:table-auto">
          <thead className="sticky top-0 border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)] font-mono text-[11px] font-bold uppercase text-[var(--text-secondary)]">
            <tr>
              <th scope="col" className="hidden px-3 py-2.5 md:table-cell">{t("auditColTime")}</th>
              <th scope="col" className="hidden px-3 py-2.5 md:table-cell">{t("auditColCategory")}</th>
              <th scope="col" className="w-20 px-2.5 py-2.5 md:w-auto md:px-3">{t("auditColStatus")}</th>
              <th scope="col" className="px-2.5 py-2.5 md:px-3">{t("auditColSummary")}</th>
              <th scope="col" className="hidden px-3 py-2.5 text-right md:table-cell">{t("auditColLatency")}</th>
              <th scope="col" className="w-28 px-2.5 py-2.5 text-right md:w-auto md:px-3">{t("auditColExpand")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {filtered.map((entry) => {
              const isOpen = expandedId === entry.id;
              return (
                <Fragment key={entry.id}>
                  <tr>
                    <td className="hidden whitespace-nowrap px-3 py-2 font-mono text-xs text-[var(--text-muted)] md:table-cell">
                      {new Date(entry.timestamp).toLocaleTimeString(
                        locale === "el" ? "el-GR" : "en-US"
                      )}
                    </td>
                    <td className="hidden px-3 py-2 font-mono font-bold text-[var(--info-text)] md:table-cell">
                      {categoryLabels[entry.category] ?? entry.category}
                    </td>
                    <td className="px-2.5 py-2 md:px-3">
                      <span
                        className={`inline-block rounded-[2px] border px-1.5 py-0.5 font-mono text-[11px] font-bold uppercase ${
                          entry.status === "ok"
                            ? "border-[var(--success-border)] bg-[var(--success-soft)] text-[var(--success-text)]"
                            : entry.status === "blocked" || entry.status === "warning"
                              ? "border-[var(--warn-border)] bg-[var(--warn-soft)] text-[var(--warn-text)]"
                              : "border-[var(--danger-border)] bg-[var(--danger-soft)] text-[var(--danger-text)]"
                        }`}
                      >
                        {entry.status}
                      </span>
                    </td>
                    <td className="break-words px-2.5 py-2 text-[var(--text-primary)] md:px-3">
                      <div className="mb-0.5 font-mono text-[11px] font-bold text-[var(--info-text)] md:hidden">
                        {categoryLabels[entry.category] ?? entry.category}
                      </div>
                      {entry.summary}
                    </td>
                    <td className="hidden whitespace-nowrap px-3 py-2 text-right font-mono text-[var(--text-muted)] md:table-cell">
                      {entry.duration_ms > 0 ? `${entry.duration_ms.toFixed(1)} ms` : "—"}
                    </td>
                    <td className="px-2.5 py-2 text-right md:px-3">
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        onClick={() => setExpandedId(isOpen ? null : entry.id)}
                        className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2.5 py-1 text-xs font-bold uppercase text-[var(--text-primary)] cursor-pointer"
                      >
                        <span>{t("auditDetailsBtn")}</span>
                        {isOpen ? (
                          <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                      </button>
                    </td>
                  </tr>
                  {isOpen && (
                    <tr className="bg-[var(--bg-elevated)]">
                      <td colSpan={6} className="px-4 py-3">
                        <pre className="max-h-48 overflow-auto font-mono text-xs text-[var(--text-primary)]">
                          {JSON.stringify(entry, null, 2)}
                        </pre>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-sm text-[var(--text-muted)]">
                  {t("auditEmpty")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
