import { ArrowRight, Bot, Cpu, Languages, Plug, X } from "lucide-react";
import type { DeskPilotConfig, OcrInfo, SafetySnapshot } from "../types/deskpilot";

interface SetupGuideProps {
  config: DeskPilotConfig | null;
  ocrInfo: OcrInfo | null;
  safety: SafetySnapshot | null;
  onNavigateTab: (tab: "inspector" | "vlm" | "safety" | "audit" | "mcp") => void;
  onDismiss: () => void;
}

export function SetupGuide({
  config,
  ocrInfo,
  safety,
  onNavigateTab,
  onDismiss,
}: SetupGuideProps) {
  const vlmReady = Boolean(config?.vlm.base_url && config?.vlm.model);
  const ocrReady = Boolean(ocrInfo?.available && (ocrInfo?.available_languages.length ?? 0) > 0);
  const isAct = safety?.mode === "act";

  return (
    <section className="mb-5 rounded-2xl border border-cyan-500/30 bg-gradient-to-br from-slate-900/95 via-slate-900/90 to-cyan-950/30 p-4 shadow-xl shadow-slate-950/60">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="inline-flex items-center gap-2 rounded-full bg-cyan-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-cyan-300 ring-1 ring-cyan-500/30">
            Quick-Start Onboarding
          </div>
          <h2 className="mt-1.5 text-sm font-semibold text-white">
            Welcome to DeskPilot — 4 steps to local-first computer use
          </h2>
          <p className="text-xs text-slate-400">
            Configure your local vision model, multi-language OCR, safety mode, and MCP assistant below. You can reopen this guide anytime from the header.
          </p>
        </div>
        <button
          onClick={onDismiss}
          title="Dismiss Quick-Start Guide"
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900/90 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-500 hover:text-white cursor-pointer"
        >
          <X className="h-3.5 w-3.5" />
          Dismiss
        </button>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {/* Step 1: Local VLM */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div>
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-cyan-300">
                <Cpu className="h-3.5 w-3.5" />
                1. Local VLM
              </span>
              <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
                {vlmReady ? config?.vlm.model : "Not set"}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">
              Recommended: <span className="font-mono text-white">Qwen3-VL-4B</span> (fastest) or{" "}
              <span className="font-mono text-white">Qwen3-VL-8B</span> (best accuracy). In LM Studio: GPU Offload Full, Flash Attention ON, Context 8192.
            </p>
          </div>
          <button
            onClick={() => onNavigateTab("vlm")}
            className="mt-3 inline-flex items-center gap-1 text-[11px] font-medium text-cyan-300 hover:text-cyan-200 cursor-pointer"
          >
            Configure & Test VLM <ArrowRight className="h-3 w-3" />
          </button>
        </div>

        {/* Step 2: Fast Local OCR */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div>
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-300">
                <Languages className="h-3.5 w-3.5" />
                2. Fast Local OCR
              </span>
              <span className="rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                {ocrReady ? `${ocrInfo?.engine}` : ocrInfo?.engine ?? "checking"}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">
              Instant (~170ms) text & paragraph grounding without GPU overhead.{" "}
              {ocrInfo?.available_languages.length
                ? `Detected: ${ocrInfo.available_languages.join(", ")}.`
                : "Install OS language packs for instant multi-language OCR."}
            </p>
          </div>
          <button
            onClick={() => onNavigateTab("vlm")}
            className="mt-3 inline-flex items-center gap-1 text-[11px] font-medium text-emerald-300 hover:text-emerald-200 cursor-pointer"
          >
            Manage OCR Languages <ArrowRight className="h-3 w-3" />
          </button>
        </div>

        {/* Step 3: Companion Orb & Safety */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div>
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-300">
                <Bot className="h-3.5 w-3.5" />
                3. Orb & Safety
              </span>
              <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] uppercase text-slate-200">
                {isAct ? "Act Mode" : "Guide Mode"}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">
              Orb eye colors: <strong className="text-white">White</strong> = Guide,{" "}
              <strong className="text-yellow-300">Yellow</strong> = Act,{" "}
              <strong className="text-red-400">Red X</strong> = Stopped. Double-Esc or double-click Orb for Emergency Stop.
            </p>
          </div>
          <button
            onClick={() => onNavigateTab("safety")}
            className="mt-3 inline-flex items-center gap-1 text-[11px] font-medium text-amber-300 hover:text-amber-200 cursor-pointer"
          >
            Customize Orb & Modes <ArrowRight className="h-3 w-3" />
          </button>
        </div>

        {/* Step 4: Connect AI Client */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div>
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-violet-300">
                <Plug className="h-3.5 w-3.5" />
                4. Connect MCP Client
              </span>
              <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-violet-300">
                15 tools
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">
              Copy ready-to-use snippets for Claude Desktop, Cursor, Antigravity, or any Streamable HTTP voice/reasoning client.
            </p>
          </div>
          <button
            onClick={() => onNavigateTab("mcp")}
            className="mt-3 inline-flex items-center gap-1 text-[11px] font-medium text-violet-300 hover:text-violet-200 cursor-pointer"
          >
            Get MCP Configs <ArrowRight className="h-3 w-3" />
          </button>
        </div>
      </div>
    </section>
  );
}
