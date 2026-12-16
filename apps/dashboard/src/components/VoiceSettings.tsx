import { useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  LogIn,
  RefreshCw,
  Save,
  SlidersHorizontal,
  Sparkles,
  Volume2,
} from "lucide-react";
import { api } from "../api/client";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type {
  DeskPilotConfig,
  VoiceBackendId,
  VoiceCapabilities,
  VoiceStatus,
} from "../types/deskpilot";

interface VoiceSettingsProps {
  config: DeskPilotConfig;
  onConfigSaved: (cfg: DeskPilotConfig) => void;
  onVoiceStatus: (status: VoiceStatus) => void;
  onOpenWizard: () => void;
}

export function VoiceSettings({
  config,
  onConfigSaved,
  onVoiceStatus,
  onOpenWizard,
}: VoiceSettingsProps) {
  const { t } = useAccessibility();
  const [draft, setDraft] = useState(config.voice);
  const [cliUsage, setCliUsage] = useState<{
    codex_calls?: number;
    codex_tokens?: number;
    codex_total_s?: number;
    codex_last_s?: number;
    codex_last_tokens?: number;
  } | null>(null);

  const refreshCliUsage = () => {
    fetch("/api/v1/voice/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d && d.cli_usage) setCliUsage(d.cli_usage);
      })
      .catch(() => {});
  };

  useEffect(() => {
    refreshCliUsage();
  }, []);
  const [caps, setCaps] = useState<VoiceCapabilities | null>(null);
  const [saving, setSaving] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [notice, setNotice] = useState<{ text: string; isError: boolean } | null>(null);
  const [audioMsg, setAudioMsg] = useState<string | null>(null);
  const dirtyRef = useRef(false);

  useEffect(() => {
    if (!dirtyRef.current) {
      setDraft(config.voice);
    }
  }, [config.voice]);

  const refreshCaps = (force = false, isMounted?: () => boolean) => {
    void api
      .getVoiceCapabilities(force)
      .then((c) => {
        if (!isMounted || isMounted()) setCaps(c);
      })
      .catch(() => {});
  };

  useEffect(() => {
    let active = true;
    refreshCaps(false, () => active);
    return () => {
      active = false;
    };
  }, []);

  const updateVoice = <K extends keyof typeof draft>(key: K, val: (typeof draft)[K]) => {
    dirtyRef.current = true;
    setDraft((prev) => ({ ...prev, [key]: val }));
  };

  const handleSelectBackend = async (backendId: VoiceBackendId) => {
    const nextVoice = { ...draft, backend: backendId };
    setDraft(nextVoice);
    setNotice(null);
    try {
      const saved = await api.saveConfig({ ...config, voice: nextVoice });
      dirtyRef.current = false;
      onConfigSaved(saved);
      const st = await api.getVoiceStatus();
      onVoiceStatus(st);
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const saved = await api.saveConfig({ ...config, voice: draft });
      dirtyRef.current = false;
      onConfigSaved(saved);
      const st = await api.getVoiceStatus();
      onVoiceStatus(st);
      setNotice({ text: t("settingsSaved"), isError: false });
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    } finally {
      setSaving(false);
    }
  };

  const handleCliLogin = async (providerId: string) => {
    setNotice(null);
    try {
      const res = await api.openCliLogin(providerId);
      setNotice({ text: res.message, isError: false });
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    }
  };

  const handleTestAudio = async () => {
    setAudioMsg(t("wizardTestingSound"));
    try {
      const res = await api.testVoiceAudio();
      setAudioMsg(
        res.ok
          ? t("audioCheckSummary", { inputs: res.inputs, outputs: res.outputs })
          : t("voiceErrNoMic")
      );
    } catch (err) {
      setAudioMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const backendCards: {
    id: VoiceBackendId;
    title: string;
    badge: string;
    desc: string;
  }[] = [
    {
      id: "subscription_cli",
      title: t("voiceExistingTitle"),
      badge: t("voiceExistingBadge"),
      desc: t("voiceExistingDesc"),
    },
    {
      id: "gemini_live",
      title: t("voiceGeminiTitle"),
      badge: t("voiceGeminiBadge"),
      desc: t("voiceGeminiDesc"),
    },
    {
      id: "local_llm",
      title: t("voiceLocalTitle"),
      badge: t("voiceLocalBadge"),
      desc: t("voiceLocalDesc"),
    },
  ];

  return (
    <div className="space-y-5">
      {/* Header + Re-run Wizard */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-xl font-bold text-[var(--text-primary)]">
          {t("voiceMethodHeading")}
        </h2>
        <button
          type="button"
          onClick={onOpenWizard}
          className="inline-flex min-h-[44px] items-center gap-2 rounded-[2px] border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
        >
          <Sparkles className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          {t("runSetupWizard")}
        </button>
      </div>

      {/* Mode Cards */}
      <div className="grid gap-3 md:grid-cols-3">
        {backendCards.map((card) => {
          const selected = draft.backend === card.id;
          return (
            <button
              key={card.id}
              type="button"
              aria-pressed={selected}
              onClick={() => void handleSelectBackend(card.id)}
              className={`rounded-none border p-4 text-left transition cursor-pointer ${
                selected
                  ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)]"
              }`}
            >
              <span className="inline-block rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-[11px] font-semibold whitespace-nowrap text-[var(--text-secondary)]">
                {card.badge}
              </span>
              <div className="mt-2 text-sm font-bold text-[var(--text-primary)]">{card.title}</div>
              <p className="mt-1.5 text-xs leading-relaxed text-[var(--text-secondary)]">
                {card.desc}
              </p>
            </button>
          );
        })}
      </div>

      {/* Active Mode Configuration */}
      <div className="dp-elevated space-y-4 rounded-none p-4 sm:p-5">
        {(draft.backend === "subscription_cli" || (draft.backend === "gemini_live" && draft.brain_delegation === "subscription_cli")) && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-bold text-[var(--text-primary)]">
                {t("voiceSelectAccount")}
              </span>
              <button
                type="button"
                onClick={() => refreshCaps(true)}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                {t("wizardRescan")}
              </button>
            </div>

            <div className="grid gap-3 md:grid-cols-3">
              {(caps?.clis ?? []).map((cli) => {
                const selected = draft.cli_provider === cli.id && cli.installed;
                const statusLabel = !cli.installed
                  ? t("wizardCliNotInstalled")
                  : cli.signed_in === true
                    ? t("wizardCliSignedIn")
                    : cli.signed_in === false
                      ? t("wizardCliSignInNeeded")
                      : t("wizardCliDetected");

                return (
                  <div
                    key={cli.id}
                    className={`flex flex-col justify-between rounded-none border p-3.5 ${
                      selected
                        ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                        : !cli.installed
                          ? "border-[var(--border-subtle)] bg-[var(--bg-surface)] opacity-60"
                          : "border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                    }`}
                  >
                    <button
                      type="button"
                      disabled={!cli.installed}
                      aria-pressed={selected}
                      onClick={() => {
                        if (!cli.installed) return;
                        updateVoice("cli_provider", cli.id as typeof draft.cli_provider);
                      }}
                      className="min-h-[44px] w-full text-left cursor-pointer disabled:cursor-not-allowed"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <span className="text-sm font-bold text-[var(--text-primary)]">
                          {cli.name}
                        </span>
                        <span className="shrink-0 whitespace-nowrap rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2 py-0.5 font-mono text-[11px] font-semibold text-[var(--text-secondary)]">
                          {statusLabel}
                        </span>
                      </div>
                      <p className="mt-1 truncate font-mono text-xs text-[var(--text-muted)]">
                        {cli.installed ? cli.auth_status || cli.path : cli.install_hint}
                      </p>
                    </button>

                    {cli.installed && (
                      <button
                        type="button"
                        onClick={() => void handleCliLogin(cli.id)}
                        className="mt-3 inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
                      >
                        <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
                        {cli.signed_in ? t("wizardReauth") : t("wizardSignIn")}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="pt-2">
              <label className="mb-1 block text-xs font-bold uppercase tracking-wide text-[var(--text-muted)]">
                CLI Model ({draft.cli_provider})
              </label>
              <select
                value={draft.cli_model ?? ""}
                onChange={(e) => setDraft((prev) => ({ ...prev, cli_model: e.target.value }))}
                className="w-full rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 text-sm text-[var(--text-primary)]"
              >
                <option value="">Auto (CLI default)</option>
                {(caps?.clis.find((c) => c.id === draft.cli_provider)?.models ?? []).map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} ({m.id})
                  </option>
                ))}
              </select>
            </div>
            {draft.cli_provider === "codex" && (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block text-xs uppercase tracking-wider text-[var(--text-secondary)]">
                    Codex Reasoning Effort
                  </label>
                  <select
                    value={draft.cli_reasoning_effort ?? "low"}
                    onChange={(e) =>
                      setDraft((prev) => ({
                        ...prev,
                        cli_reasoning_effort: e.target.value as "low" | "medium" | "high",
                      }))
                    }
                    className="w-full rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 text-sm text-[var(--text-primary)]"
                  >
                    <option value="low">Low (Fastest — recommended for voice)</option>
                    <option value="medium">Medium (Balanced)</option>
                    <option value="high">High (Deep reasoning — slower)</option>
                  </select>
                </div>

                <div className="flex items-center justify-between rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 text-xs text-[var(--text-secondary)]">
                  <span>
                    Codex Session:{" "}
                    <strong className="text-[var(--text-primary)]">
                      {cliUsage?.codex_calls ?? 0}
                    </strong>{" "}
                    calls ·{" "}
                    <strong className="text-[var(--text-primary)]">
                      {(cliUsage?.codex_tokens ?? 0).toLocaleString()}
                    </strong>{" "}
                    tokens
                    {cliUsage?.codex_last_s ? ` · last ${cliUsage.codex_last_s}s` : ""}
                  </span>
                  <button
                    type="button"
                    onClick={refreshCliUsage}
                    className="rounded-[2px] border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] text-[var(--text-primary)] hover:bg-[var(--bg-surface)]"
                  >
                    Refresh
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {draft.backend === "gemini_live" && (
          <div className="mb-3 rounded-lg border border-zinc-800 bg-zinc-900/60 p-3">
            <label className="mb-1 block text-xs font-medium text-zinc-400">
              Execution Brain (Action Delegation)
            </label>
            <select
              value={draft.brain_delegation ?? "direct"}
              onChange={(e) => updateVoice("brain_delegation", e.target.value as "direct" | "subscription_cli")}
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-sm text-zinc-100"
            >
              <option value="direct">Direct — Gemini Live calls DeskPilot tools directly</option>
              <option value="subscription_cli">Subscription CLI — Gemini Live for Voice, Codex/Claude CLI for Actions</option>
            </select>
          </div>
        )}
        {draft.backend === "gemini_live" && (
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <label
                  htmlFor="voice-gemini-key"
                  className="dp-kicker inline-flex items-center gap-1.5"
                >
                  <KeyRound className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                  {t("wizardGeminiKeyLabel")}
                </label>
                <a
                  href="https://aistudio.google.com/apikey"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex min-h-[44px] items-center gap-1 text-xs font-semibold text-[var(--info)] underline"
                >
                  {t("wizardGetFreeKey")}
                  <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              </div>
              <div className="flex gap-2">
                <input
                  id="voice-gemini-key"
                  type={showKey ? "text" : "password"}
                  value={draft.gemini_api_key}
                  onChange={(e) => updateVoice("gemini_api_key", e.target.value)}
                  placeholder="AIza..."
                  className="dp-input min-h-[44px] flex-1 rounded-[2px] px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => setShowKey((s) => !s)}
                  className="inline-flex min-h-[44px] items-center gap-1 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 text-xs font-bold uppercase text-[var(--text-primary)] cursor-pointer"
                >
                  {showKey ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                  {showKey ? t("wizardHideKey") : t("wizardShowKey")}
                </button>
              </div>
            </div>
            <div>
              <label htmlFor="voice-gemini-voice" className="dp-kicker mb-1 block">
                {t("wizardVoiceOutputLabel")}
              </label>
              <select
                id="voice-gemini-voice"
                value={draft.gemini_voice}
                onChange={(e) => updateVoice("gemini_voice", e.target.value)}
                className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              >
                {["Puck", "Charon", "Kore", "Fenrir", "Aoede"].map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {draft.backend === "local_llm" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="voice-local-url"
                className="dp-kicker mb-1 inline-flex items-center gap-1.5"
              >
                <Cpu className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                {t("voiceEndpointLabel")}
              </label>
              <input
                id="voice-local-url"
                type="text"
                value={draft.local_llm_base_url}
                onChange={(e) => updateVoice("local_llm_base_url", e.target.value)}
                placeholder={config.vlm.base_url}
                className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="voice-local-model" className="dp-kicker mb-1 block">
                {t("voiceLocalModelLabel")}
              </label>
              <input
                id="voice-local-model"
                type="text"
                value={draft.local_llm_model}
                onChange={(e) => updateVoice("local_llm_model", e.target.value)}
                placeholder={config.vlm.model}
                className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              />
            </div>
          </div>
        )}

        {/* Voice & Microphone Controls */}
        <div className="border-t border-[var(--border-subtle)] pt-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-[var(--text-primary)]">
              {t("voiceAudioControls")}
            </h3>
            <button
              type="button"
              onClick={() => void handleTestAudio()}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
            >
              <Volume2 className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              {t("wizardTestSound")}
            </button>
          </div>

          {audioMsg && (
            <p role="status" aria-live="polite" className="mb-3 text-xs font-semibold text-[var(--info-text)]">
              {audioMsg}
            </p>
          )}

          <div className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {draft.backend !== "gemini_live" ? (
              <div>
                <label htmlFor="voice-tts-voice" className="dp-kicker mb-1 block">
                  {t("wizardVoiceOutputLabel")}
                </label>
                <select
                  id="voice-tts-voice"
                  value={draft.tts_voice || "en-US-AvaMultilingualNeural"}
                  onChange={(e) => updateVoice("tts_voice", e.target.value)}
                  className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                >
                  {(
                    caps?.tts.neural_voices ?? [
                      {
                        id: "en-US-AvaMultilingualNeural",
                        label: "Ava (Multilingual · English / Ελληνικά)",
                      },
                      { id: "el-GR-AthinaNeural", label: "Athina (Ελληνικά)" },
                      { id: "el-GR-NestorasNeural", label: "Nestoras (Ελληνικά)" },
                    ]
                  ).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <div>
                <label htmlFor="voice-gemini-model" className="dp-kicker mb-1 block">
                  {t("voiceModelLabel")}
                </label>
                <select
                  id="voice-gemini-model"
                  value={draft.gemini_model}
                  onChange={(e) => updateVoice("gemini_model", e.target.value)}
                  className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                >
                  <option value="gemini-3.8-live">gemini-3.8-live</option>
                  <option value="gemini-3.8-live-extended-thinking">
                    gemini-3.8-live-extended-thinking
                  </option>
                </select>
              </div>
            )}

            <div>
              <label htmlFor="voice-activation-mode" className="dp-kicker mb-1 block">
                {t("voiceActivationLabel")}
              </label>
              <select
                id="voice-activation-mode"
                value={draft.activation_mode}
                onChange={(e) =>
                  updateVoice("activation_mode", e.target.value as typeof draft.activation_mode)
                }
                className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              >
                <option value="toggle">{t("wizardTalkToggle")}</option>
                <option value="continuous">{t("wizardTalkContinuous")}</option>
                <option value="push_to_talk">{t("wizardTalkPtt")}</option>
              </select>
            </div>

            <div>
              <label htmlFor="voice-mic-select" className="dp-kicker mb-1 block">
                {t("voiceMicLabel")}
              </label>
              <select
                id="voice-mic-select"
                value={draft.input_device}
                onChange={(e) => updateVoice("input_device", e.target.value)}
                className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              >
                <option value="default">{t("voiceSystemDefault")}</option>
                {(caps?.devices.inputs ?? []).map((d) => (
                  <option key={d.id} value={String(d.id)}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="voice-speaker-select" className="dp-kicker mb-1 block">
                {t("voiceSpeakerLabel")}
              </label>
              <select
                id="voice-speaker-select"
                value={draft.output_device}
                onChange={(e) => updateVoice("output_device", e.target.value)}
                className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              >
                <option value="default">{t("voiceSystemDefault")}</option>
                {(caps?.devices.outputs ?? []).map((d) => (
                  <option key={d.id} value={String(d.id)}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        {/* Advanced Speech & Prompt Drawer */}
        <div className="border-t border-[var(--border-subtle)] pt-3">
          <button
            type="button"
            aria-expanded={showAdvanced}
            onClick={() => setShowAdvanced((s) => !s)}
            className="inline-flex min-h-[44px] items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            <span>{t("voiceAdvancedToggle")}</span>
            {showAdvanced ? (
              <ChevronUp className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
            )}
          </button>

          {showAdvanced && (
            <div className="mt-3 space-y-4 rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <div>
                  <label htmlFor="voice-ptt-hotkey" className="dp-kicker mb-1 block">
                    {t("voiceHotkeyLabel")}
                  </label>
                  <input
                    id="voice-ptt-hotkey"
                    type="text"
                    value={draft.ptt_hotkey}
                    onChange={(e) => updateVoice("ptt_hotkey", e.target.value)}
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-xs"
                  />
                </div>
                <div>
                  <label htmlFor="voice-stt-model" className="dp-kicker mb-1 block">
                    {t("voiceSttModel")}
                  </label>
                  <select
                    id="voice-stt-model"
                    value={draft.stt_model}
                    onChange={(e) => updateVoice("stt_model", e.target.value)}
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  >
                    <option value="tiny">tiny</option>
                    <option value="whisper-large-v3-turbo">whisper-large-v3-turbo (Groq)</option>
                    <option value="base">base</option>
                    <option value="small">small</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="voice-stt-engine" className="dp-kicker mb-1 block">
                    {t("voiceSttEngine")}
                  </label>
                  <select
                    id="voice-stt-engine"
                    value={draft.stt_engine}
                    onChange={(e) =>
                      updateVoice("stt_engine", e.target.value as typeof draft.stt_engine)
                    }
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  >
                    <option value="auto">{t("voiceSttAuto")}</option>
                    <option value="faster_whisper">faster-whisper</option>
                    <option value="openai_compatible">{t("voiceSttHttp")}</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="voice-tts-engine" className="dp-kicker mb-1 block">
                    {t("voiceTtsEngine")}
                  </label>
                  <select
                    id="voice-tts-engine"
                    value={draft.tts_engine}
                    onChange={(e) =>
                      updateVoice("tts_engine", e.target.value as typeof draft.tts_engine)
                    }
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  >
                    <option value="auto">{t("voiceTtsAuto")}</option>
                    <option value="edge_neural">Edge Neural</option>
                    <option value="os_native">{t("voiceTtsNative")}</option>
                    <option value="openai_compatible">{t("voiceTtsHttp")}</option>
                    <option value="none">{t("voiceTtsMuted")}</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="voice-cli-timeout" className="dp-kicker mb-1 block">
                    {t("voiceCliTimeout")}
                  </label>
                  <input
                    id="voice-cli-timeout"
                    type="number"
                    min={5}
                    max={180}
                    value={draft.cli_timeout_s}
                    onChange={(e) => updateVoice("cli_timeout_s", Number(e.target.value) || 45)}
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="voice-stt-url" className="dp-kicker mb-1 block">
                    {t("voiceCustomSttUrl")}
                  </label>
                  <input
                    id="voice-stt-url"
                    type="text"
                    value={draft.stt_endpoint}
                    onChange={(e) => updateVoice("stt_endpoint", e.target.value)}
                    placeholder="http://localhost:8001/v1"
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  />
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        updateVoice("stt_engine", "openai_compatible" as typeof draft.stt_engine);
                        updateVoice("stt_endpoint", "https://api.groq.com/openai/v1");
                        updateVoice("stt_model", "whisper-large-v3-turbo");
                      }}
                      className="dp-btn rounded-[2px] border border-[var(--dp-border)] px-2.5 py-1 text-xs"
                    >
                      Use Groq Whisper Preset
                    </button>
                  </div>
                </div>
                <div>
                  <label htmlFor="voice-stt-language" className="mb-1 block text-xs font-medium">
                    STT Language
                  </label>
                  <select
                    id="voice-stt-language"
                    value={draft.stt_language || "auto"}
                    onChange={(e) => updateVoice("stt_language", e.target.value)}
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  >
                    <option value="auto">Auto-detect</option>
                    <option value="en">English (en)</option>
                    <option value="el">Greek (el)</option>
                    <option value="de">German (de)</option>
                    <option value="fr">French (fr)</option>
                    <option value="es">Spanish (es)</option>
                    <option value="it">Italian (it)</option>
                    <option value="pt">Portuguese (pt)</option>
                    <option value="ja">Japanese (ja)</option>
                    <option value="zh">Chinese (zh)</option>
                  </select>
             </div>
             <div>
               <label htmlFor="voice-stt-api-key" className="mb-1 block text-xs font-medium">
                 STT API Key (Optional / Groq)
               </label>
               <input
                 id="voice-stt-api-key"
                 type="password"
                 value={draft.stt_api_key || ""}
                 onChange={(e) => updateVoice("stt_api_key", e.target.value)}
                 placeholder="gsk_..."
                 className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
               />
                </div>
                <div>
                  <label htmlFor="voice-tts-url" className="dp-kicker mb-1 block">
                    {t("voiceCustomTtsUrl")}
                  </label>
                  <input
                    id="voice-tts-url"
                    type="text"
                    value={draft.tts_endpoint}
                    onChange={(e) => updateVoice("tts_endpoint", e.target.value)}
                    placeholder="http://localhost:8880/v1"
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <label className="flex min-h-[44px] cursor-pointer items-center gap-2 text-sm font-medium text-[var(--text-primary)]">
                <input
                  type="checkbox"
                  checked={draft.barge_in}
                  onChange={(e) => updateVoice("barge_in", e.target.checked)}
                  className="h-5 w-5 accent-[var(--accent)]"
                />
                {t("voiceBargeIn")}
              </label>

              {draft.cli_provider === "custom" && (
                <div>
                  <label htmlFor="voice-custom-cmd" className="dp-kicker mb-1 block">
                    {t("voiceCustomCmd")}
                  </label>
                  <input
                    id="voice-custom-cmd"
                    type="text"
                    value={draft.cli_custom_command}
                    onChange={(e) => updateVoice("cli_custom_command", e.target.value)}
                    placeholder='my-agent --ask "{prompt}"'
                    className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-xs"
                  />
                </div>
              )}

              <div>
                <label htmlFor="voice-system-prompt" className="dp-kicker mb-1 block">
                  {t("voiceSystemPrompt")}
                </label>
                <textarea
                  id="voice-system-prompt"
                  rows={2}
                  value={draft.system_prompt}
                  onChange={(e) => updateVoice("system_prompt", e.target.value)}
                  placeholder={t("voiceSystemPromptHint")}
                  className="dp-input w-full rounded-[2px] px-3 py-2 text-sm"
                />
              </div>
            </div>
          )}
        </div>

        {/* Save Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
      <label className="dp-elevated flex cursor-pointer items-center justify-between gap-3 rounded-none p-4">
        <div>
          <p className="text-sm font-bold text-[var(--text-primary)]">Text-Only Mode (No Mic / No Voice)</p>
          <p className="text-xs text-[var(--text-muted)]">
            Replies in text only (Skydive style) without opening your microphone or speaking aloud.
          </p>
        </div>
        <input
          type="checkbox"
          checked={Boolean(draft.text_only)}
          onChange={(e) => setDraft((prev) => ({ ...prev, text_only: e.target.checked }))}
          className="h-5 w-5 accent-[var(--accent)]"
        />
      </label>


          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="inline-flex min-h-[48px] items-center gap-2 rounded-[2px] bg-[var(--accent)] px-5 py-2.5 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] hover:bg-[var(--accent-hover)] disabled:opacity-60 cursor-pointer"
          >
            <Save className="h-4 w-4" aria-hidden="true" />
            <span>{saving ? t("saving") : t("saveSettings")}</span>
          </button>

          {notice && (
            <span
              role={notice.isError ? "alert" : "status"}
              aria-live={notice.isError ? "assertive" : "polite"}
              className={`text-sm font-semibold ${
                notice.isError ? "text-[var(--danger-text)]" : "text-[var(--success-text)]"
              }`}
            >
              {notice.text}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
