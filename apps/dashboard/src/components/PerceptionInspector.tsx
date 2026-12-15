import { useEffect, useState } from "react";
import { Crosshair, Layers, Play, RefreshCw, Search, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { PerceptionMode, PerceptionResult, SafetyMode, UIElement } from "../types/deskpilot";

interface PerceptionInspectorProps {
  safetyMode: SafetyMode;
}

export function PerceptionInspector({ safetyMode }: PerceptionInspectorProps) {
  const [mode, setMode] = useState<PerceptionMode>("auto");
  const [query, setQuery] = useState("");
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<PerceptionResult | null>(null);
  const [showTree, setShowTree] = useState(true);
  const [showVlm, setShowVlm] = useState(true);
  const [selected, setSelected] = useState<UIElement | null>(null);
  const [filterText, setFilterText] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const runInspect = async () => {
    setLoading(true);
    setStatusMsg(null);
    try {
      const res = await api.inspectScreen({
        mode,
        query: query.trim() || undefined,
        include_screenshot: true,
      });
      setResult(res);
      setSelected(null);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void runInspect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      void runInspect();
    }, 2200);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRefresh, mode, query]);

  const highlightElement = async (el: UIElement) => {
    try {
      await api.showOverlay({
        label: `${el.role}: ${el.name || el.id}`,
        x: el.bbox.x,
        y: el.bbox.y,
        width: el.bbox.width,
        height: el.bbox.height,
        style: "arrow",
        color: el.source === "vlm" ? "#f59e0b" : "#10b981",
        duration_ms: 4500,
      });
      setStatusMsg(`Highlighted ${el.id} on live desktop.`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const clickElement = async (el: UIElement) => {
    try {
      const res = await api.executeAction({
        action: "click",
        x: el.bbox.x + Math.floor(el.bbox.width / 2),
        y: el.bbox.y + Math.floor(el.bbox.height / 2),
        label: `Click ${el.name || el.id}`,
      });
      setStatusMsg(res.message);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const treeEls = result?.elements.filter((e) => e.source !== "vlm") ?? [];
  const vlmEls = [
    ...(result?.elements.filter((e) => e.source === "vlm") ?? []),
    ...(result?.vlm_elements ?? []),
  ];
  const dedupVlm = Array.from(new Map(vlmEls.map((e) => [e.id, e])).values());

  const screenW = result?.diff?.screen_width || result?.screenshot_width || 1920;
  const screenH = result?.diff?.screen_height || result?.screenshot_height || 1080;

  const visibleRows = [...(showTree ? treeEls : []), ...(showVlm ? dedupVlm : [])].filter((el) => {
    if (!filterText.trim()) return true;
    const q = filterText.toLowerCase();
    return el.name.toLowerCase().includes(q) || el.role.toLowerCase().includes(q) || el.id.toLowerCase().includes(q);
  });

  return (
    <div className="space-y-4">
      {/* Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3">
        <div className="flex flex-wrap items-center gap-2">
          {(["auto", "tree", "vision", "compare"] as PerceptionMode[]).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium capitalize transition cursor-pointer ${
                mode === m
                  ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40"
                  : "bg-slate-950 text-slate-400 ring-1 ring-slate-800 hover:text-slate-200"
              }`}
            >
              {m === "compare" ? "Compare (Tree vs VLM)" : m}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Optional target query (triggers VLM if missing)"
              className="w-64 rounded-lg border border-slate-800 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <label className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="accent-emerald-500"
            />
            Auto (2s)
          </label>
          <button
            onClick={() => void runInspect()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Inspect Screen
          </button>
        </div>
      </div>

      {/* Latency & Window summary */}
      {result && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 col-span-2">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Active Window</div>
            <div className="mt-1 truncate text-sm font-medium text-white" title={result.window.title}>
              {result.window.title || "Untitled"}
            </div>
            <div className="mt-0.5 flex items-center gap-2 font-mono text-[11px] text-slate-400">
              <span>{result.window.app_name || "unknown"}</span>
              {result.window.is_blacklisted && (
                <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-amber-300">BLACKLISTED</span>
              )}
              {result.fallback_triggered && (
                <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-300">VLM Fallback</span>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Tree Path</div>
            <div className="mt-1 font-mono text-lg font-semibold text-emerald-400">
              {result.timings.tree_ms.toFixed(1)} ms
            </div>
            <div className="text-[11px] text-slate-500">{treeEls.length} OS elements</div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Frame Diff</div>
            <div className="mt-1 font-mono text-lg font-semibold text-cyan-400">
              {result.timings.diff_ms.toFixed(1)} ms
            </div>
            <div className="text-[11px] text-slate-500">
              {((result.diff?.diff_ratio ?? 0) * 100).toFixed(2)}% changed
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">VLM Fallback</div>
            <div className="mt-1 font-mono text-lg font-semibold text-amber-400">
              {result.timings.vlm_ms.toFixed(1)} ms
            </div>
            <div className="text-[11px] text-slate-500">{dedupVlm.length} VLM detections</div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Total Pipeline</div>
            <div className="mt-1 font-mono text-lg font-semibold text-white">
              {result.timings.total_ms.toFixed(1)} ms
            </div>
            <div className="text-[11px] text-slate-500">mode: {result.mode_used}</div>
          </div>
        </div>
      )}

      {result?.fallback_reason && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
          {result.fallback_reason}
        </div>
      )}
      {statusMsg && (
        <div className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-200">
          {statusMsg}
        </div>
      )}

      {/* Main split: Screenshot Canvas + Element Inspector Table */}
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 lg:col-span-7">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-200">
              <Layers className="h-4 w-4 text-emerald-400" />
              Screen Perception Overlay
            </div>
            <div className="flex items-center gap-3 text-xs">
              <label className="inline-flex items-center gap-1.5 text-emerald-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={showTree}
                  onChange={(e) => setShowTree(e.target.checked)}
                  className="accent-emerald-500"
                />
                OS Tree ({treeEls.length})
              </label>
              <label className="inline-flex items-center gap-1.5 text-amber-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={showVlm}
                  onChange={(e) => setShowVlm(e.target.checked)}
                  className="accent-amber-500"
                />
                VLM ({dedupVlm.length})
              </label>
            </div>
          </div>

          <div className="relative overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
            {result?.screenshot_b64 ? (
              <div className="relative w-full">
                <img
                  src={`data:image/jpeg;base64,${result.screenshot_b64}`}
                  alt="Captured screen"
                  className="block w-full select-none"
                />
                <svg
                  viewBox={`0 0 ${screenW} ${screenH}`}
                  className="absolute inset-0 h-full w-full"
                  preserveAspectRatio="none"
                >
                  {showTree &&
                    treeEls.map((el) => {
                      const isSel = selected?.id === el.id;
                      return (
                        <g
                          key={`t-${el.id}`}
                          onClick={() => setSelected(el)}
                          className="cursor-pointer"
                        >
                          <rect
                            x={el.bbox.x}
                            y={el.bbox.y}
                            width={el.bbox.width}
                            height={el.bbox.height}
                            fill={isSel ? "rgba(16,185,129,0.22)" : "rgba(16,185,129,0.06)"}
                            stroke="#10b981"
                            strokeWidth={isSel ? 4 : 2}
                          />
                        </g>
                      );
                    })}
                  {showVlm &&
                    dedupVlm.map((el) => {
                      const isSel = selected?.id === el.id;
                      return (
                        <g
                          key={`v-${el.id}`}
                          onClick={() => setSelected(el)}
                          className="cursor-pointer"
                        >
                          <rect
                            x={el.bbox.x}
                            y={el.bbox.y}
                            width={el.bbox.width}
                            height={el.bbox.height}
                            fill={isSel ? "rgba(245,158,11,0.25)" : "rgba(245,158,11,0.08)"}
                            stroke="#f59e0b"
                            strokeDasharray="6 4"
                            strokeWidth={isSel ? 4 : 2}
                          />
                        </g>
                      );
                    })}
                </svg>
              </div>
            ) : (
              <div className="flex h-72 items-center justify-center text-xs text-slate-500">
                {result?.window.is_blacklisted
                  ? "Screenshot redacted because active window is blacklisted."
                  : "Click Inspect Screen to capture live perception."}
              </div>
            )}
          </div>

          {selected && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs">
              <div>
                <span className="font-mono font-semibold text-emerald-300">{selected.id}</span>{" "}
                <span className="text-slate-300">[{selected.role}]</span>{" "}
                <span className="font-medium text-white">{selected.name || "(unnamed)"}</span>
                <div className="font-mono text-[11px] text-slate-400">
                  bbox: [{selected.bbox.x}, {selected.bbox.y}, {selected.bbox.width}, {selected.bbox.height}]
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => void highlightElement(selected)}
                  className="inline-flex items-center gap-1 rounded-md bg-emerald-500/20 px-2.5 py-1.5 font-medium text-emerald-300 ring-1 ring-emerald-500/40 hover:bg-emerald-500/30 cursor-pointer"
                >
                  <Crosshair className="h-3.5 w-3.5" />
                  Highlight on Desktop
                </button>
                <button
                  onClick={() => void clickElement(selected)}
                  disabled={safetyMode !== "act"}
                  title={safetyMode !== "act" ? "Switch to Act Mode to execute clicks" : "Execute click"}
                  className="inline-flex items-center gap-1 rounded-md bg-sky-500/20 px-2.5 py-1.5 font-medium text-sky-300 ring-1 ring-sky-500/40 hover:bg-sky-500/30 disabled:opacity-40 cursor-pointer"
                >
                  <Play className="h-3.5 w-3.5" />
                  Click
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Element Table */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 lg:col-span-5">
          <div className="mb-2 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-200">
              <Sparkles className="h-4 w-4 text-cyan-400" />
              Detected Elements ({visibleRows.length})
            </div>
            <input
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder="Filter elements..."
              className="w-40 rounded-md border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
            />
          </div>

          <div className="max-h-[440px] overflow-y-auto rounded-lg border border-slate-800/80">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-slate-950 text-[11px] uppercase text-slate-400">
                <tr>
                  <th className="px-2.5 py-2">ID</th>
                  <th className="px-2.5 py-2">Role</th>
                  <th className="px-2.5 py-2">Label</th>
                  <th className="px-2.5 py-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {visibleRows.map((el) => (
                  <tr
                    key={`${el.source}-${el.id}`}
                    onClick={() => setSelected(el)}
                    className={`cursor-pointer transition hover:bg-slate-800/60 ${
                      selected?.id === el.id ? "bg-slate-800/80" : ""
                    }`}
                  >
                    <td className="px-2.5 py-1.5 font-mono text-emerald-300">{el.id}</td>
                    <td className="px-2.5 py-1.5 text-slate-300">
                      <span
                        className={`mr-1 inline-block h-1.5 w-1.5 rounded-full ${
                          el.source === "vlm" ? "bg-amber-400" : "bg-emerald-400"
                        }`}
                      />
                      {el.role}
                    </td>
                    <td className="max-w-[170px] truncate px-2.5 py-1.5 text-slate-100" title={el.name}>
                      {el.name || <span className="text-slate-500">(unnamed)</span>}
                    </td>
                    <td className="px-2.5 py-1.5 text-right">
                      <button
                        onClick={(ev) => {
                          ev.stopPropagation();
                          void highlightElement(el);
                        }}
                        className="rounded border border-slate-700 px-1.5 py-0.5 text-[11px] text-slate-300 hover:border-emerald-500 hover:text-emerald-300 cursor-pointer"
                      >
                        Guide
                      </button>
                    </td>
                  </tr>
                ))}
                {visibleRows.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-3 py-8 text-center text-slate-500">
                      No elements match current filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
