import { useCallback, useEffect, useRef, useState } from "react";
import { Crosshair, Layers, Play, RefreshCw, Search, Sparkles } from "lucide-react";
import { api } from "../api/client";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type { PerceptionMode, PerceptionResult, SafetyMode, UIElement } from "../types/deskpilot";

interface PerceptionInspectorProps {
  safetyMode: SafetyMode;
}

export function PerceptionInspector({ safetyMode }: PerceptionInspectorProps) {
  const { t } = useAccessibility();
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

  const mountedRef = useRef(true);
  const inFlightRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const runInspect = useCallback(async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setLoading(true);
    setStatusMsg(null);
    try {
      const res = await api.inspectScreen({
        mode,
        query: query.trim() || undefined,
        include_screenshot: true,
      });
      if (!mountedRef.current) return;
      setResult(res);
      setSelected(null);
    } catch (err) {
      if (!mountedRef.current) return;
      setStatusMsg(err instanceof Error ? err.message : String(err));
    } finally {
      inFlightRef.current = false;
      if (mountedRef.current) setLoading(false);
    }
  }, [mode, query]);

  useEffect(() => {
    void runInspect();
  }, [runInspect]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      void runInspect();
    }, 2200);
    return () => window.clearInterval(id);
  }, [autoRefresh, runInspect]);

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
      if (mountedRef.current) {
        setStatusMsg(`${t("inspectorHighlightBtn")}: ${el.name || el.id}`);
      }
    } catch (err) {
      if (mountedRef.current) {
        setStatusMsg(err instanceof Error ? err.message : String(err));
      }
    }
  };

  const clickElement = async (el: UIElement) => {
    try {
      const res = await api.executeAction({
        action: "click",
        x: el.bbox.x + Math.floor(el.bbox.width / 2),
        y: el.bbox.y + Math.floor(el.bbox.height / 2),
        label: `${t("inspectorClickBtn")} ${el.name || el.id}`,
      });
      if (mountedRef.current) {
        setStatusMsg(res.message);
      }
    } catch (err) {
      if (mountedRef.current) {
        setStatusMsg(err instanceof Error ? err.message : String(err));
      }
    }
  };

  const modeLabels: Record<PerceptionMode, string> = {
    auto: t("inspectorModeAuto"),
    tree: t("inspectorModeTree"),
    vision: t("inspectorModeVision"),
    compare: t("inspectorModeCompare"),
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
    return (
      el.name.toLowerCase().includes(q) ||
      el.role.toLowerCase().includes(q) ||
      el.id.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-4">
      <div>
        <h2 className="font-display text-xl font-bold text-[var(--text-primary)]">
          {t("inspectorTitle")}
        </h2>
        <p className="text-sm text-[var(--text-secondary)]">{t("inspectorDesc")}</p>
      </div>

      {/* Controls */}
      <div className="dp-elevated flex flex-wrap items-center justify-between gap-3 rounded-none p-3.5">
        <div role="group" aria-label={t("inspectorTitle")} className="flex flex-wrap items-center gap-1.5">
          {(["auto", "tree", "vision", "compare"] as PerceptionMode[]).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`min-h-[44px] rounded-[2px] border px-3.5 py-2 text-xs font-bold uppercase tracking-wide transition cursor-pointer ${
                mode === m
                  ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
              }`}
            >
              {modeLabels[m]}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-[var(--text-muted)]"
              aria-hidden="true"
            />
            <input
              aria-label={t("inspectorQueryPlaceholder")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t("inspectorQueryPlaceholder")}
              className="dp-input min-h-[44px] w-full rounded-[2px] py-2 pl-9 pr-3 text-xs sm:w-64"
            />
          </div>
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)]">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="h-4 w-4 accent-[var(--accent)]"
            />
            {t("inspectorAutoRefresh")}
          </label>
          <button
            type="button"
            disabled={loading}
            onClick={() => void runInspect()}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] bg-[var(--accent)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] disabled:opacity-60 cursor-pointer"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            {t("inspectorInspectBtn")}
          </button>
        </div>
      </div>

      {/* Summary */}
      {result && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
          <div className="dp-elevated col-span-2 rounded-none p-3.5">
            <div className="dp-kicker">{t("inspectorActiveWindow")}</div>
            <div
              className="mt-1 truncate text-sm font-bold text-[var(--text-primary)]"
              title={result.window.title}
            >
              {result.window.title || t("inspectorUntitled")}
            </div>
            <div className="mt-0.5 font-mono text-xs text-[var(--text-secondary)]">
              {result.window.app_name || t("inspectorUnknownApp")}
            </div>
          </div>

          <div className="dp-elevated rounded-none p-3.5">
            <div className="dp-kicker">{t("inspectorTreeTime")}</div>
            <div className="mt-1 font-mono text-base font-bold text-[var(--text-primary)]">
              {result.timings.tree_ms.toFixed(1)} ms
            </div>
          </div>

          <div className="dp-elevated rounded-none p-3.5">
            <div className="dp-kicker">{t("inspectorDiffTime")}</div>
            <div className="mt-1 font-mono text-base font-bold text-[var(--text-primary)]">
              {result.timings.diff_ms.toFixed(1)} ms
            </div>
          </div>

          <div className="dp-elevated rounded-none p-3.5">
            <div className="dp-kicker">{t("inspectorVlmTime")}</div>
            <div className="mt-1 font-mono text-base font-bold text-[var(--text-primary)]">
              {result.timings.vlm_ms.toFixed(1)} ms
            </div>
          </div>

          <div className="dp-elevated rounded-none p-3.5">
            <div className="dp-kicker">{t("inspectorTotalTime")}</div>
            <div className="mt-1 font-mono text-base font-bold text-[var(--text-primary)]">
              {result.timings.total_ms.toFixed(1)} ms
            </div>
          </div>
        </div>
      )}

      {statusMsg && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-none border border-l-4 border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-2.5 text-xs font-semibold text-[var(--text-primary)]"
        >
          {statusMsg}
        </div>
      )}

      {/* Split View */}
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="dp-elevated min-w-0 rounded-none p-4 lg:col-span-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
              <Layers className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              {t("inspectorOverlayTitle")}
            </div>
            <div className="flex items-center gap-3 text-xs">
              <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                <input
                  type="checkbox"
                  checked={showTree}
                  onChange={(e) => setShowTree(e.target.checked)}
                  className="h-4 w-4 accent-[var(--accent)]"
                />
                OS ({treeEls.length})
              </label>
              <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                <input
                  type="checkbox"
                  checked={showVlm}
                  onChange={(e) => setShowVlm(e.target.checked)}
                  className="h-4 w-4 accent-[var(--accent)]"
                />
                VLM ({dedupVlm.length})
              </label>
            </div>
          </div>

          <div className="relative overflow-hidden rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            {result?.screenshot_b64 ? (
              <div className="relative w-full">
                <img
                  src={`data:image/jpeg;base64,${result.screenshot_b64}`}
                  alt={t("inspectorOverlayTitle")}
                  className="block w-full select-none"
                />
                <svg
                  viewBox={`0 0 ${screenW} ${screenH}`}
                  className="pointer-events-none absolute inset-0 h-full w-full"
                  preserveAspectRatio="none"
                  aria-hidden="true"
                >
                  {showTree &&
                    treeEls.map((el) => {
                      const isSel = selected?.id === el.id;
                      return (
                        <rect
                          key={`t-${el.id}`}
                          x={el.bbox.x}
                          y={el.bbox.y}
                          width={el.bbox.width}
                          height={el.bbox.height}
                          fill={isSel ? "rgba(16,185,129,0.22)" : "rgba(16,185,129,0.06)"}
                          stroke="#10b981"
                          strokeWidth={isSel ? 4 : 2}
                        />
                      );
                    })}
                  {showVlm &&
                    dedupVlm.map((el) => {
                      const isSel = selected?.id === el.id;
                      return (
                        <rect
                          key={`v-${el.id}`}
                          x={el.bbox.x}
                          y={el.bbox.y}
                          width={el.bbox.width}
                          height={el.bbox.height}
                          fill={isSel ? "rgba(245,158,11,0.25)" : "rgba(245,158,11,0.08)"}
                          stroke="#f59e0b"
                          strokeDasharray="6 4"
                          strokeWidth={isSel ? 4 : 2}
                        />
                      );
                    })}
                </svg>
              </div>
            ) : (
              <div className="flex h-64 items-center justify-center p-6 text-center text-sm text-[var(--text-muted)]">
                {t("inspectorEmpty")}
              </div>
            )}
          </div>

          {selected && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-xs">
              <div>
                <span className="font-mono font-bold text-[var(--accent)]">{selected.id}</span>{" "}
                <span className="text-[var(--text-secondary)]">[{selected.role}]</span>{" "}
                <span className="font-bold text-[var(--text-primary)]">
                  {selected.name || t("inspectorUnnamed")}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void highlightElement(selected)}
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-1.5 font-bold uppercase text-[var(--text-primary)] cursor-pointer"
                >
                  <Crosshair className="h-4 w-4" aria-hidden="true" />
                  {t("inspectorHighlightBtn")}
                </button>
                <button
                  type="button"
                  onClick={() => void clickElement(selected)}
                  disabled={safetyMode !== "act"}
                  title={safetyMode !== "act" ? t("inspectorClickDisabledTip") : t("inspectorClickBtn")}
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] border border-[var(--info-border)] bg-[var(--info-soft)] px-3 py-1.5 font-bold uppercase text-[var(--info-text)] disabled:opacity-40 cursor-pointer"
                >
                  <Play className="h-4 w-4" aria-hidden="true" />
                  {t("inspectorClickBtn")}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Element Table */}
        <div className="dp-elevated min-w-0 rounded-none p-4 lg:col-span-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--text-primary)]">
              <Sparkles className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              {t("inspectorElementsTitle")} ({visibleRows.length})
            </div>
            <input
              aria-label={t("inspectorFilterPlaceholder")}
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder={t("inspectorFilterPlaceholder")}
              className="dp-input min-h-[44px] w-44 rounded-[2px] px-3 py-1.5 text-xs"
            />
          </div>

          <div className="max-h-[420px] overflow-auto rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <table className="w-full table-fixed text-left text-xs">
              <thead className="sticky top-0 border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)] font-mono text-[11px] font-bold uppercase text-[var(--text-secondary)]">
                <tr>
                  <th scope="col" className="w-14 px-2 py-2">{t("inspectorColId")}</th>
                  <th scope="col" className="w-20 px-2 py-2">{t("inspectorColRole")}</th>
                  <th scope="col" className="px-2 py-2">{t("inspectorColLabel")}</th>
                  <th scope="col" className="w-28 px-2 py-2 text-right">{t("inspectorColAction")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {visibleRows.map((el) => (
                  <tr
                    key={`${el.source}-${el.id}`}
                    className={selected?.id === el.id ? "bg-[var(--accent-soft)]" : ""}
                  >
                    <td className="px-2.5 py-2 font-mono">
                      <button
                        type="button"
                        onClick={() => setSelected(el)}
                        className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-[2px] px-2 font-bold text-[var(--accent)] underline cursor-pointer"
                      >
                        {el.id}
                      </button>
                    </td>
                    <td className="px-2.5 py-2 text-[var(--text-secondary)]">{el.role}</td>
                    <td
                      className="max-w-[140px] truncate px-2.5 py-2 text-[var(--text-primary)]"
                      title={el.name}
                    >
                      {el.name || t("inspectorUnnamed")}
                    </td>
                    <td className="px-2.5 py-2 text-right">
                      <button
                        type="button"
                        onClick={() => void highlightElement(el)}
                        className="min-h-[44px] rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2.5 py-1 text-xs font-bold uppercase text-[var(--text-primary)] cursor-pointer"
                      >
                        {t("inspectorHighlightBtn")}
                      </button>
                    </td>
                  </tr>
                ))}
                {visibleRows.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-3 py-8 text-center text-[var(--text-muted)]">
                      {t("inspectorNoMatch")}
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
