import { useEffect, useState } from "react";
import { Check, Copy, Plug, Wrench } from "lucide-react";
import { api } from "../api/client";
import type { McpSnippet } from "../types/deskpilot";

const MCP_TOOLS = [
  {
    name: "get_screen_state",
    args: "mode='auto'|'tree'|'vision'|'compare', query?, max_elements=50, include_diff=True",
    desc: "Returns active window context, compact interactive UI controls, and fast frame diff.",
  },
  {
    name: "find_element",
    args: "target, mode='auto'",
    desc: "Fuzzy-matches OS Accessibility Tree first and falls back to local VLM if absent.",
  },
  {
    name: "list_windows",
    args: "(no args)",
    desc: "Lists open desktop windows with active, minimized, maximized, and bounds metadata.",
  },
  {
    name: "control_window",
    args: "action='minimize'|'maximize'|'restore'|'focus'|'close'|'snap_left'|'snap_right', target?",
    desc: "Instant native OS window control on the active window or a named app/title.",
  },
  {
    name: "launch_or_open",
    args: "target, kind='auto'|'app'|'url'|'path'",
    desc: "Launches desktop apps, opens URLs in default browser, or opens files/folders.",
  },
  {
    name: "click_target",
    args: "target, action='click'|'double_click'|'right_click', mode='auto'",
    desc: "1-step semantic locate + verified click via fast OS tree or local VLM fallback.",
  },
  {
    name: "type_into",
    args: "text, target?, press_enter=False, clear_first=False, mode='auto'",
    desc: "1-step semantic focus, optional clear, full Unicode typing, and optional Enter.",
  },
  {
    name: "perform_action",
    args: "action, element_id?, x?, y?, to_x?, to_y?, text?, keys?, delta_y?, preview_overlay=True",
    desc: "Low-level verified click, drag, type, hotkey (incl. volume/media keys), or scroll.",
  },
  {
    name: "clipboard_action",
    args: "action='read'|'write', text?",
    desc: "Reads or writes system clipboard while respecting window blacklist and Act mode.",
  },
  {
    name: "guide_user",
    args: "label, element_id?, x?, y?, width?, height?, style='box'|'arrow', duration_ms=5000",
    desc: "Draws a transparent click-through highlight/arrow on screen. Safe in Guide Mode.",
  },
  {
    name: "annotate_screen",
    args: "items, coord_space='pixel'|'norm1000', clear_existing=False",
    desc: "Draws rich AR Whiteboard shapes, freehand lines, highlights, spotlights, and floating glass notes on screen.",
  },
  {
    name: "clear_overlay",
    args: "annotation_id?",
    desc: "Clears all active screen overlay annotations (or a specific annotation by ID).",
  },
  {
    name: "inspect_region",
    args: "x, y, width, height, prompt?",
    desc: "On-demand high-resolution region capture + VLM OCR/visual reading.",
  },
  {
    name: "describe_screen",
    args: "prompt?",
    desc: "Captures the active window and asks the local VLM to read web pages, YouTube videos, or visual content.",
  },
  {
    name: "get_safety_status",
    args: "(no args)",
    desc: "Returns current Safety Mode (guide/act), kill-switch state, and active blacklist.",
  },
];

export function McpHub() {
  const [snippets, setSnippets] = useState<Record<string, McpSnippet>>({});
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    void api.getMcpSnippets().then((res) => setSnippets(res.snippets));
  }, []);

  const copy = async (key: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 1800);
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <div className="flex items-center gap-2 text-sm font-medium text-white">
          <Plug className="h-4 w-4 text-emerald-400" />
          Plug-and-Play MCP Client Snippets
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Connect Antigravity, Claude Desktop, Cursor, or any Streamable HTTP MCP client. In stdio mode, DeskPilot
          automatically shares state with this running Web Cockpit, Companion Pet, and Kill-Switch.
        </p>

        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          {Object.entries(snippets).map(([key, item]) => (
            <div
              key={key}
              className={`flex flex-col justify-between rounded-xl border p-3.5 ${
                key.startsWith("antigravity")
                  ? "border-emerald-500/40 bg-emerald-950/15"
                  : "border-slate-800 bg-slate-950/80"
              }`}
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <h4 className="text-xs font-semibold text-white">{item.title}</h4>
                  <button
                    onClick={() => void copy(key, item.code)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:border-emerald-500 cursor-pointer"
                  >
                    {copiedKey === key ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-400" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        Copy
                      </>
                    )}
                  </button>
                </div>
                <p className="mt-1 text-[11px] text-slate-400">{item.description}</p>
              </div>
              <pre className="mt-2.5 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] text-emerald-200">
                {item.code}
              </pre>
            </div>
          ))}
        </div>
      </div>

      {/* Tool Reference */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-medium text-white">
          <Wrench className="h-4 w-4 text-cyan-400" />
          Token-Efficient MCP Tool Surface
        </div>
        <div className="grid gap-2.5 md:grid-cols-2">
          {MCP_TOOLS.map((t) => (
            <div key={t.name} className="rounded-lg border border-slate-800 bg-slate-950 p-3">
              <div className="font-mono text-xs font-semibold text-cyan-300">{t.name}</div>
              <div className="mt-0.5 font-mono text-[11px] text-slate-500">({t.args})</div>
              <p className="mt-1 text-xs text-slate-300">{t.desc}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
