import { useState } from "react";
import { Download, ScrollText, Trash2 } from "lucide-react";
import type { AuditEntry } from "../types/deskpilot";

interface AuditLogProps {
  entries: AuditEntry[];
  onClear: () => void;
}

export function AuditLog({ entries, onClear }: AuditLogProps) {
  const [catFilter, setCatFilter] = useState("all");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const filtered = entries.filter((e) => (catFilter === "all" ? true : e.category === catFilter));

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
    <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-medium text-white">
          <ScrollText className="h-4 w-4 text-emerald-400" />
          Real-Time Audit Stream ({filtered.length})
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {["all", "perception", "overlay", "action", "safety", "vlm", "system"].map((c) => (
            <button
              key={c}
              onClick={() => setCatFilter(c)}
              className={`rounded-md px-2.5 py-1 text-xs capitalize cursor-pointer ${
                catFilter === c
                  ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40"
                  : "bg-slate-950 text-slate-400 ring-1 ring-slate-800 hover:text-slate-200"
              }`}
            >
              {c}
            </button>
          ))}
          <button
            onClick={exportJson}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 hover:border-slate-500 cursor-pointer"
          >
            <Download className="h-3.5 w-3.5" />
            Export
          </button>
          <button
            onClick={onClear}
            className="inline-flex items-center gap-1 rounded-md border border-red-500/30 bg-red-500/10 px-2.5 py-1 text-xs text-red-300 hover:bg-red-500/20 cursor-pointer"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear
          </button>
        </div>
      </div>

      <div className="max-h-[540px] overflow-y-auto rounded-lg border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-slate-950 text-[11px] uppercase text-slate-400">
            <tr>
              <th className="px-3 py-2">Time</th>
              <th className="px-3 py-2">Category</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Summary</th>
              <th className="px-3 py-2 text-right">Latency</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {filtered.map((entry) => {
              const isOpen = expandedId === entry.id;
              return (
                <>
                  <tr
                    key={entry.id}
                    onClick={() => setExpandedId(isOpen ? null : entry.id)}
                    className="cursor-pointer hover:bg-slate-800/50"
                  >
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-slate-400">
                      {new Date(entry.timestamp).toLocaleTimeString()}
                    </td>
                    <td className="px-3 py-2 font-mono text-cyan-300">{entry.category}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                          entry.status === "ok"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : entry.status === "blocked" || entry.status === "warning"
                            ? "bg-amber-500/15 text-amber-300"
                            : "bg-red-500/15 text-red-300"
                        }`}
                      >
                        {entry.status}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-slate-200">{entry.summary}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right font-mono text-slate-400">
                      {entry.duration_ms > 0 ? `${entry.duration_ms.toFixed(1)} ms` : "—"}
                    </td>
                  </tr>
                  {isOpen && (
                    <tr key={`${entry.id}-detail`} className="bg-slate-950/90">
                      <td colSpan={5} className="px-3 py-2">
                        <pre className="max-h-48 overflow-auto font-mono text-[11px] text-slate-300">
                          {JSON.stringify(entry, null, 2)}
                        </pre>
                      </td>
                    </tr>
                  )}
                </>
              );
            })}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-10 text-center text-slate-500">
                  No audit events recorded yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
