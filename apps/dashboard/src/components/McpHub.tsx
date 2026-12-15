import { useEffect, useRef, useState } from "react";
import { Check, Copy, Plug, Wrench } from "lucide-react";
import { api } from "../api/client";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type { TranslationKey } from "../i18n/translations";
import type { McpSnippet } from "../types/deskpilot";

const MCP_TOOL_NAMES = [
  "get_screen_state",
  "find_element",
  "list_windows",
  "control_window",
  "launch_or_open",
  "click_target",
  "type_into",
  "perform_action",
  "clipboard_action",
  "guide_user",
  "annotate_screen",
  "clear_overlay",
  "inspect_region",
  "describe_screen",
  "get_safety_status",
] as const;

function renderFormattedText(text: string) {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, idx) =>
    part.startsWith("`") && part.endsWith("`") && part.length > 2 ? (
      <code
        key={idx}
        className="rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--text-primary)]"
      >
        {part.slice(1, -1)}
      </code>
    ) : (
      <span key={idx}>{part}</span>
    )
  );
}

export function McpHub() {
  const { t } = useAccessibility();
  const [snippets, setSnippets] = useState<Record<string, McpSnippet>>({});
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [copyError, setCopyError] = useState<string | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    let active = true;
    void api
      .getMcpSnippets()
      .then((res) => {
        if (active) setSnippets(res.snippets);
      })
      .catch(() => {});
    return () => {
      active = false;
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const copy = async (key: string, text: string) => {
    setCopyError(null);
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
    }
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      timerRef.current = window.setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      setCopyError(t("mcpCopyFailed"));
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h2 className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]">
          <Plug className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
          {t("mcpTitle")}
        </h2>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("mcpDesc")}</p>
      </div>

      <div aria-live="polite" className="sr-only">
        {copiedKey ? t("mcpCopiedAnnouncement") : ""}
      </div>

      {copyError && (
        <div
          role="alert"
          className="rounded-none border border-l-4 border-[var(--danger-border)] bg-[var(--danger-soft)] px-4 py-2.5 text-xs font-semibold text-[var(--danger-text)]"
        >
          {copyError}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {Object.entries(snippets).map(([key, item]) => (
          <div
            key={key}
            className="dp-elevated min-w-0 flex flex-col justify-between rounded-none p-4"
          >
            <div className="min-w-0">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-[var(--text-primary)]">{item.title}</h3>
                <button
                  type="button"
                  onClick={() => void copy(key, item.code)}
                  className="inline-flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
                >
                  {copiedKey === key ? (
                    <>
                      <Check className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
                      <span>{t("mcpCopied")}</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-4 w-4" aria-hidden="true" />
                      <span>{t("mcpCopy")}</span>
                    </>
                  )}
                </button>
              </div>
              <p className="mt-1 break-words text-xs text-[var(--text-secondary)]">
                {renderFormattedText(item.description)}
              </p>
            </div>
            <pre className="mt-3 max-w-full overflow-x-auto rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 font-mono text-xs text-[var(--text-primary)]">
              {item.code}
            </pre>
          </div>
        ))}
      </div>

      <section aria-labelledby="mcp-tools-heading" className="space-y-3">
        <h3
          id="mcp-tools-heading"
          className="font-display inline-flex items-center gap-2 text-lg font-bold text-[var(--text-primary)]"
        >
          <Wrench className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          {t("mcpToolsTitle")}
        </h3>
        <div className="grid gap-2.5 md:grid-cols-2">
          {MCP_TOOL_NAMES.map((toolName) => (
            <div key={toolName} className="dp-elevated min-w-0 rounded-none p-3">
              <div className="font-mono text-xs font-bold text-[var(--accent)]">{toolName}</div>
              <p className="mt-1 text-xs text-[var(--text-secondary)]">
                {t(`mcpTool_${toolName}` as TranslationKey)}
              </p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
