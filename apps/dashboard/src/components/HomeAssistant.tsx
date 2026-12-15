import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Mic,
  MicOff,
  OctagonAlert,
  Play,
  Send,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
  Wrench,
} from "lucide-react";
import { api } from "../api/client";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type {
  DeskPilotConfig,
  VoiceCapabilities,
  VoiceStatus,
} from "../types/deskpilot";

interface HomeAssistantProps {
  config: DeskPilotConfig;
  voiceStatus: VoiceStatus | null;
  killed: boolean;
  onConfigSaved: (cfg: DeskPilotConfig) => void;
  onVoiceStatus: (status: VoiceStatus) => void;
  onOpenWizard: () => void;
  onOpenVoiceSettings: () => void;
}

export function HomeAssistant({
  config,
  voiceStatus,
  killed,
  onConfigSaved,
  onVoiceStatus,
  onOpenWizard,
  onOpenVoiceSettings,
}: HomeAssistantProps) {
  const { t } = useAccessibility();
  const [caps, setCaps] = useState<VoiceCapabilities | null>(null);
  const [quickText, setQuickText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [showTools, setShowTools] = useState(false);

  useEffect(() => {
    let active = true;
    void api
      .getVoiceCapabilities(false)
      .then((c) => {
        if (active) setCaps(c);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const v = config.voice;
  const activeCli = caps?.clis.find((c) => c.id === v.cli_provider);

  let brainReady = false;
  if (v.backend === "subscription_cli") {
    if (v.cli_provider === "custom") {
      brainReady = Boolean(v.cli_custom_command.trim());
    } else {
      brainReady = Boolean(activeCli?.installed && activeCli.signed_in !== false);
    }
  } else if (v.backend === "gemini_live") {
    brainReady = Boolean(v.gemini_api_key.trim());
  } else {
    brainReady = Boolean(
      (v.local_llm_base_url || config.vlm.base_url).trim() &&
        (v.local_llm_model || config.vlm.model).trim()
    );
  }

  const micReady = caps ? Boolean(caps.audio_available && caps.devices.inputs.length > 0) : true;
  const needsSetup = caps !== null && (!brainReady || !micReady);

  const state = voiceStatus?.state ?? "off";
  const isBusy = busy || state === "thinking" || state === "speaking" || state === "listening";
  const levelPct = Math.round(Math.min(1, Math.max(0, voiceStatus?.audio_level ?? 0)) * 100);
  const transcript = (voiceStatus?.transcript ?? []).filter(
    (item) => showTools || item.role !== "tool"
  );

  const stateLabel = killed
    ? t("statusStopped")
    : state === "listening"
      ? t("stateListening")
      : state === "thinking"
        ? t("stateThinking")
        : state === "speaking"
          ? t("stateSpeaking")
          : state === "error"
            ? t("stateError")
            : voiceStatus?.running
              ? t("stateIdle")
              : t("stateOff");

  const friendlyBackend = (raw: string) => {
    if (showTools) return raw;
    if (raw === "subscription_cli") return t("backendFriendlySub");
    if (raw === "gemini_live") return t("backendFriendlyGemini");
    if (raw === "local_llm") return t("backendFriendlyLocal");
    return raw;
  };

  const handleToggleMic = async () => {
    if (killed) return;
    setBusy(true);
    setNotice(null);
    try {
      const st = await api.toggleVoice();
      onVoiceStatus(st);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleStartStop = async () => {
    if (killed) return;
    setBusy(true);
    setNotice(null);
    try {
      if (voiceStatus?.running) {
        const st = await api.stopVoice();
        onVoiceStatus(st);
      } else {
        const saved = await api.saveConfig({ ...config, voice: { ...v, enabled: true } });
        onConfigSaved(saved);
        const st = await api.startVoice();
        onVoiceStatus(st);
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleInterrupt = async () => {
    try {
      const st = await api.interruptVoice();
      onVoiceStatus(st);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    }
  };

  const sendPrompt = async (textToSend: string, clearInput = false) => {
    if (killed) return;
    const clean = textToSend.trim();
    if (!clean) return;
    setBusy(true);
    setNotice(null);
    try {
      const st = await api.sendVoiceText(clean);
      onVoiceStatus(st);
      if (clearInput) setQuickText("");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void sendPrompt(quickText, true);
  };

  return (
    <div className="space-y-6">
      {/* Main Architectural Voice Console */}
      <section aria-labelledby="assistant-heading" className="dp-surface rounded-none p-5 sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-[2px] border border-[var(--accent-border)] bg-[var(--accent-soft)]">
              <Mic className="h-6 w-6 text-[var(--accent)]" aria-hidden="true" />
            </div>
            <div>
              <h1
                id="assistant-heading"
                className="font-display text-2xl font-bold text-[var(--text-primary)]"
              >
                {t("assistantHeading")}
              </h1>
              <p
                role="status"
                aria-live="polite"
                className="mt-0.5 font-mono text-xs font-semibold uppercase tracking-wider text-[var(--text-secondary)]"
              >
                {stateLabel}
              </p>
            </div>
          </div>

          {/* Primary Actions */}
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={busy || killed}
              aria-pressed={Boolean(voiceStatus?.ptt_active)}
              onClick={() => void handleToggleMic()}
              className={`inline-flex min-h-[52px] items-center gap-2.5 rounded-[2px] px-6 py-3 text-sm font-bold uppercase tracking-wide transition cursor-pointer disabled:cursor-not-allowed disabled:opacity-55 ${
                voiceStatus?.ptt_active
                  ? "bg-[var(--danger)] text-[var(--danger-fg)] hover:bg-[var(--danger-hover)]"
                  : "bg-[var(--accent)] text-[var(--accent-fg)] hover:bg-[var(--accent-hover)]"
              }`}
            >
              {voiceStatus?.ptt_active ? (
                <MicOff className="h-5 w-5 shrink-0" aria-hidden="true" />
              ) : (
                <Mic className="h-5 w-5 shrink-0" aria-hidden="true" />
              )}
              <span>{voiceStatus?.ptt_active ? t("stopTalking") : t("talkNow")}</span>
            </button>

            {state === "speaking" && (
              <button
                type="button"
                onClick={() => void handleInterrupt()}
                className="inline-flex min-h-[52px] items-center gap-2 rounded-[2px] border border-[var(--warn-border)] bg-[var(--warn-soft)] px-4 py-3 text-xs font-bold uppercase tracking-wide text-[var(--warn-text)] cursor-pointer"
              >
                <VolumeX className="h-5 w-5" aria-hidden="true" />
                <span>{t("stopSpeaking")}</span>
              </button>
            )}

            <button
              type="button"
              disabled={busy || killed}
              onClick={() => void handleStartStop()}
              className="inline-flex min-h-[52px] items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-3 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] hover:border-[var(--border-strong)] disabled:cursor-not-allowed disabled:opacity-55 cursor-pointer"
            >
              {voiceStatus?.running ? (
                <Square className="h-4 w-4 text-[var(--danger-icon)]" aria-hidden="true" />
              ) : (
                <Play className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
              )}
              <span>{voiceStatus?.running ? t("stopAssistant") : t("startAssistant")}</span>
            </button>
          </div>
        </div>

        {/* Hairline Audio Level Meter */}
        <div className="mt-4 flex items-center gap-3">
          <Volume2 className="h-4 w-4 shrink-0 text-[var(--text-muted)]" aria-hidden="true" />
          <div
            role="progressbar"
            aria-label={t("micLevelLabel")}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={levelPct}
            className="h-1.5 flex-1 overflow-hidden rounded-none border border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
          >
            <div
              className="h-full bg-[var(--accent)] transition-all duration-75"
              style={{ width: `${levelPct}%` }}
            />
          </div>
        </div>

        {/* Status Callout */}
        {killed ? (
          <div
            role="status"
            className="mt-4 flex items-center gap-2.5 rounded-none border border-l-4 border-[var(--danger-border)] bg-[var(--danger-soft)] px-4 py-3 text-sm font-semibold text-[var(--danger-text)]"
          >
            <OctagonAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{t("readyPausedText")}</span>
          </div>
        ) : caps === null ? null : needsSetup ? (
          <div
            role="region"
            aria-label={t("actionNeededTitle")}
            className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-none border border-l-4 border-[var(--warn-border)] bg-[var(--warn-soft)] p-4"
          >
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[var(--warn)]" aria-hidden="true" />
              <div>
                <p className="text-sm font-bold text-[var(--text-primary)]">
                  {t("actionNeededTitle")}
                </p>
                <p className="mt-0.5 text-sm text-[var(--text-secondary)]">
                  {!brainReady ? t("voiceErrNoBrain") : t("voiceErrNoMic")}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={onOpenWizard}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] bg-[var(--accent)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer"
              >
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                {t("fixInWizard")}
              </button>
              <button
                type="button"
                onClick={onOpenVoiceSettings}
                className="inline-flex min-h-[44px] items-center rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
              >
                {t("fixInSettings")}
              </button>
            </div>
          </div>
        ) : isBusy ? (
          <div
            role="status"
            className="mt-4 flex items-center gap-2 rounded-none border border-l-4 border-[var(--info-border)] bg-[var(--info-soft)] px-4 py-2.5 text-sm font-semibold text-[var(--info-text)]"
          >
            <span>{t("readyBusyText")}</span>
          </div>
        ) : (
          <div className="mt-4 flex items-center gap-2 rounded-none border border-l-4 border-[var(--success-border)] bg-[var(--success-soft)] px-4 py-2.5 text-sm font-medium text-[var(--success-text)]">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{t("readyStripText")}</span>
          </div>
        )}

        {(voiceStatus?.error || notice) && (
          <div
            role="alert"
            className="mt-3 rounded-none border border-l-4 border-[var(--danger-border)] bg-[var(--danger-soft)] px-4 py-3 text-sm font-medium text-[var(--danger-text)]"
          >
            {voiceStatus?.error || notice}
          </div>
        )}

        {/* Type Instead Form + Starter Prompts */}
        <form onSubmit={handleSubmit} className="mt-5 space-y-2.5">
          <label
            htmlFor="home-quick-command"
            className="block text-sm font-bold text-[var(--text-primary)]"
          >
            {t("typeInsteadLabel")}
          </label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              id="home-quick-command"
              type="text"
              disabled={killed}
              value={quickText}
              onChange={(e) => setQuickText(e.target.value)}
              placeholder={t("typeInsteadPlaceholder")}
              className="dp-input min-h-[48px] flex-1 rounded-[2px] px-4 py-2.5 text-base disabled:opacity-55"
            />
            <button
              type="submit"
              disabled={busy || killed || !quickText.trim()}
              className="inline-flex min-h-[48px] items-center justify-center gap-2 rounded-[2px] border border-[var(--accent-border)] bg-[var(--accent)] px-6 py-2.5 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:border-[var(--border-subtle)] disabled:bg-[var(--bg-elevated)] disabled:text-[var(--text-secondary)] cursor-pointer"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              <span>{t("sendButton")}</span>
            </button>
          </div>
        </form>

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-4">
          <span className="dp-kicker mr-1">{t("starterLabel")}</span>
          {[t("starter1"), t("starter2"), t("starter3")].map((promptText) => (
            <button
              key={promptText}
              type="button"
              disabled={busy || killed}
              onClick={() => void sendPrompt(promptText)}
              className="min-h-[44px] rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3.5 py-2 text-xs font-semibold text-[var(--text-primary)] hover:border-[var(--accent)] disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
            >
              {promptText}
            </button>
          ))}
        </div>
      </section>

      {/* Editorial Conversation Feed */}
      <section aria-labelledby="conversation-heading" className="dp-surface rounded-none p-5 sm:p-7">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3">
          <h2
            id="conversation-heading"
            className="font-display text-xl font-bold text-[var(--text-primary)]"
          >
            {t("conversationTitle")}
          </h2>
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-xs font-semibold text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={showTools}
              onChange={(e) => setShowTools(e.target.checked)}
              className="h-4 w-4 accent-[var(--accent)]"
            />
            {t("showTechnicalActions")}
          </label>
        </div>

        <div aria-live="polite" className="space-y-3">
          {transcript.length === 0 ? (
            <p className="rounded-none border border-dashed border-[var(--border-subtle)] p-6 text-center text-sm text-[var(--text-muted)]">
              {t("conversationEmpty")}
            </p>
          ) : (
            <div className="max-h-96 space-y-3 overflow-y-auto pr-1">
              {transcript.map((item) => (
                <article
                  key={item.id}
                  className={`rounded-none border p-4 text-sm ${
                    item.role === "user"
                      ? "border-[var(--accent-border)] border-l-4 bg-[var(--accent-soft)] text-[var(--text-primary)]"
                      : item.role === "tool"
                        ? "border-[var(--border-subtle)] bg-[var(--bg-elevated)] font-mono text-xs text-[var(--text-secondary)]"
                        : "border-[var(--border-subtle)] border-l-4 border-l-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                  }`}
                >
                  <div className="mb-1.5 flex items-center justify-between font-mono text-[11px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                    <span className="inline-flex items-center gap-1.5">
                      {item.role === "tool" && <Wrench className="h-3.5 w-3.5" aria-hidden="true" />}
                      {item.role === "user"
                        ? t("roleUser")
                        : item.role === "tool"
                          ? t("roleTool")
                          : item.role === "system"
                            ? t("roleSystem")
                            : t("roleAssistant")}
                    </span>
                    <span>{friendlyBackend(item.backend)}</span>
                  </div>
                  <div className="whitespace-pre-wrap leading-relaxed">{item.text}</div>
                </article>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
