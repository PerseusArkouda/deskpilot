import { useEffect, useId, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  LogIn,
  Mic,
  RefreshCw,
  Shield,
  Volume2,
  X,
  Zap,
} from "lucide-react";
import { api } from "../api/client";
import {
  useAccessibility,
  type FontScale,
  type ThemeMode,
} from "../contexts/AccessibilityContext";
import type {
  DeskPilotConfig,
  OcrInfo,
  SafetyMode,
  VoiceActivationMode,
  VoiceBackendId,
  VoiceCapabilities,
  VoiceConfig,
  VoiceStatus,
} from "../types/deskpilot";

interface OnboardingWizardProps {
  config: DeskPilotConfig;
  ocrInfo: OcrInfo | null;
  safetyMode: SafetyMode;
  onModeChange: (mode: SafetyMode) => void;
  onComplete: (savedConfig: DeskPilotConfig, voiceStatus?: VoiceStatus) => void;
  onSkip: () => void;
}

export function OnboardingWizard({
  config,
  ocrInfo,
  safetyMode: currentSafetyMode,
  onModeChange,
  onComplete,
  onSkip,
}: OnboardingWizardProps) {
  const { locale, theme, fontScale, setTheme, setFontScale, t } = useAccessibility();
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [caps, setCaps] = useState<VoiceCapabilities | null>(null);
  const [voiceDraft, setVoiceDraft] = useState<VoiceConfig>(() => ({
    ...config.voice,
    activation_mode:
      config.voice.activation_mode === "push_to_talk" ? "toggle" : config.voice.activation_mode,
    tts_voice:
      config.voice.tts_voice ||
      (locale === "el" ? "el-GR-AthinaNeural" : "en-US-AvaMultilingualNeural"),
  }));
  const [safetyMode, setSafetyMode] = useState<SafetyMode>(currentSafetyMode);
  const [showKey, setShowKey] = useState(false);
  const [showLocalOption, setShowLocalOption] = useState(
    config.voice.backend === "local_llm"
  );
  const [audioTestMsg, setAudioTestMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [finishing, setFinishing] = useState(false);

  const userPickedBackendRef = useRef(false);
  const safetyLabelId = useId();
  const talkLabelId = useId();
  const themeGroupId = useId();
  const sizeGroupId = useId();

  useEffect(() => {
    setSafetyMode(currentSafetyMode);
  }, [currentSafetyMode]);

  const loadCaps = (refresh = false, isMounted?: () => boolean) => {
    void api
      .getVoiceCapabilities(refresh)
      .then((c) => {
        if (isMounted && !isMounted()) return;
        setCaps(c);
        if (!refresh && !userPickedBackendRef.current && !config.voice.gemini_api_key.trim()) {
          const readyCli = c.clis.find((cli) => cli.installed && cli.signed_in !== false);
          if (readyCli) {
            setVoiceDraft((prev) => ({
              ...prev,
              backend: "subscription_cli",
              cli_provider: readyCli.id as typeof prev.cli_provider,
            }));
          }
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    let active = true;
    loadCaps(false, () => active);
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeCli = caps?.clis.find((c) => c.id === voiceDraft.cli_provider);
  const readyCli = caps?.clis.find((c) => c.installed && c.signed_in !== false);

  let brainReady = false;
  if (voiceDraft.backend === "subscription_cli") {
    brainReady = Boolean(activeCli?.installed && activeCli.signed_in !== false);
  } else if (voiceDraft.backend === "gemini_live") {
    brainReady = Boolean(voiceDraft.gemini_api_key.trim());
  } else {
    brainReady = Boolean(
      (voiceDraft.local_llm_base_url || config.vlm.base_url).trim() &&
        (voiceDraft.local_llm_model || config.vlm.model).trim()
    );
  }

  const micCount = caps?.devices.inputs.length ?? 0;
  const micReady = Boolean(caps?.audio_available && micCount > 0);
  const ttsReady = voiceDraft.backend === "gemini_live" || Boolean(caps?.tts.ready);
  const ocrReady = Boolean(ocrInfo?.available);

  const handleCliLogin = async (providerId: string) => {
    setNotice(null);
    try {
      const res = await api.openCliLogin(providerId);
      setNotice(res.message);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    }
  };

  const handleTestAudio = async () => {
    setAudioTestMsg(t("wizardTestingSound"));
    try {
      const res = await api.testVoiceAudio();
      setAudioTestMsg(
        res.ok
          ? t("audioCheckSummary", { inputs: res.inputs, outputs: res.outputs })
          : t("voiceErrNoMic")
      );
    } catch (err) {
      setAudioTestMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleFinish = async () => {
    setFinishing(true);
    setNotice(null);
    try {
      const nextConfig: DeskPilotConfig = {
        ...config,
        safety: { ...config.safety, mode: safetyMode },
        voice: {
          ...voiceDraft,
          enabled: brainReady,
        },
      };
      const saved = await api.saveConfig(nextConfig);
      let st: VoiceStatus | undefined;
      if (brainReady) {
        try {
          st = await api.startVoice();
        } catch {
          // Do not block onboarding completion if audio/daemon cannot start voice immediately
        }
      }
      onComplete(saved, st);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
      setFinishing(false);
    }
  };

  const selectBackend = (b: VoiceBackendId) => {
    userPickedBackendRef.current = true;
    if (b !== "local_llm") {
      setShowLocalOption(false);
    }
    setVoiceDraft((prev) => ({ ...prev, backend: b }));
  };

  const handleSafetySelect = (mode: SafetyMode) => {
    setSafetyMode(mode);
    onModeChange(mode);
  };

  return (
    <section
      aria-labelledby="wizard-heading"
      className="dp-surface mx-auto max-w-4xl rounded-none p-5 sm:p-8"
    >
      {/* Wizard Top Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border-subtle)] pb-5">
        <div>
          <div className="dp-kicker">{t("wizardStepProgress", { step })}</div>
          <h1
            id="wizard-heading"
            className="font-display mt-1.5 text-3xl font-bold text-[var(--text-primary)]"
          >
            {t("wizardTitle")}
          </h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("wizardSubtitle")}</p>
        </div>

        <button
          type="button"
          onClick={onSkip}
          className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
        >
          <X className="h-4 w-4" aria-hidden="true" />
          {t("wizardSkip")}
        </button>
      </div>

      {/* Editorial Numbered Step Bar */}
      <ol
        aria-label={t("wizardStepsLabel")}
        className="mt-4 grid grid-cols-3 border-b border-[var(--border-subtle)]"
      >
        {[
          { num: 1, code: "01", label: t("wizardStep1Title").replace(/^\d+\.\s*/, "") },
          { num: 2, code: "02", label: t("wizardStep2Title").replace(/^\d+\.\s*/, "") },
          { num: 3, code: "03", label: t("wizardStep3Title").replace(/^\d+\.\s*/, "") },
        ].map((item) => {
          const active = step === item.num;
          const done = step > item.num;
          return (
            <li key={item.num}>
              <button
                type="button"
                onClick={() => setStep(item.num as 1 | 2 | 3)}
                aria-current={active ? "step" : undefined}
                className={`-mb-px flex min-h-[48px] w-full items-center gap-2 border-b-2 px-3 py-2.5 text-left text-xs font-bold transition cursor-pointer ${
                  active
                    ? "border-[var(--accent)] text-[var(--text-primary)]"
                    : done
                      ? "border-[var(--success)] text-[var(--success-text)]"
                      : "border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                <span className="font-mono text-[11px]">{item.code}</span>
                {done && <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                <span className="truncate">{item.label}</span>
              </button>
            </li>
          );
        })}
      </ol>

      {notice && (
        <div
          role="alert"
          className="mt-4 rounded-none border border-l-4 border-[var(--warn-border)] bg-[var(--warn-soft)] p-3.5 text-sm font-semibold text-[var(--warn-text)]"
        >
          {notice}
        </div>
      )}

      {/* STEP 1: Connect Your Assistant */}
      {step === 1 && (
        <div className="mt-6 space-y-5">
          <div>
            <h2 className="font-display text-xl font-bold text-[var(--text-primary)]">
              {t("wizardStep1Title")}
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("wizardStep1Desc")}</p>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            {/* Choice A: Existing Account */}
            <button
              type="button"
              aria-pressed={voiceDraft.backend === "subscription_cli"}
              onClick={() => selectBackend("subscription_cli")}
              className={`flex flex-col justify-between rounded-none border p-5 text-left transition cursor-pointer ${
                voiceDraft.backend === "subscription_cli"
                  ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)]"
              }`}
            >
              <div>
                <span className="inline-block rounded-[2px] border border-[var(--success-border)] bg-[var(--success-soft)] px-2 py-0.5 font-mono text-[11px] font-bold uppercase whitespace-nowrap text-[var(--success-text)]">
                  {readyCli ? t("wizardReadyNowBadge") : t("wizardChoiceSubBadge")}
                </span>
                <div className="mt-2 text-base font-bold text-[var(--text-primary)]">
                  {t("wizardChoiceSubTitle")}
                </div>
                <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
                  {t("wizardChoiceSubDesc")}
                </p>
              </div>
            </button>

            {/* Choice B: Gemini Live */}
            <button
              type="button"
              aria-pressed={voiceDraft.backend === "gemini_live"}
              onClick={() => selectBackend("gemini_live")}
              className={`flex flex-col justify-between rounded-none border p-5 text-left transition cursor-pointer ${
                voiceDraft.backend === "gemini_live"
                  ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)]"
              }`}
            >
              <div>
                <span className="inline-block rounded-[2px] border border-[var(--info-border)] bg-[var(--info-soft)] px-2 py-0.5 font-mono text-[11px] font-bold uppercase whitespace-nowrap text-[var(--info-text)]">
                  {t("wizardChoiceGeminiBadge")}
                </span>
                <div className="mt-2 text-base font-bold text-[var(--text-primary)]">
                  {t("wizardChoiceGeminiTitle")}
                </div>
                <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
                  {t("wizardChoiceGeminiDesc")}
                </p>
              </div>
            </button>
          </div>

          {/* Details for selected option */}
          {voiceDraft.backend === "subscription_cli" && (
            <div className="dp-elevated space-y-3 rounded-none p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-bold text-[var(--text-primary)]">
                  {t("voiceSelectAccount")}
                </span>
                <button
                  type="button"
                  onClick={() => loadCaps(true)}
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  {t("wizardRescan")}
                </button>
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                {(caps?.clis ?? []).map((cli) => {
                  const selected = voiceDraft.cli_provider === cli.id && cli.installed;
                  const statusText = !cli.installed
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
                          userPickedBackendRef.current = true;
                          setVoiceDraft((prev) => ({
                            ...prev,
                            cli_provider: cli.id as typeof prev.cli_provider,
                          }));
                        }}
                        className="min-h-[44px] w-full text-left cursor-pointer disabled:cursor-not-allowed"
                      >
                        <div className="text-sm font-bold text-[var(--text-primary)]">{cli.name}</div>
                        <div className="mt-1 font-mono text-[11px] font-semibold uppercase text-[var(--text-secondary)]">
                          {statusText}
                        </div>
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
            </div>
          )}

          {voiceDraft.backend === "gemini_live" && (
            <div className="dp-elevated space-y-3 rounded-none p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label
                  htmlFor="wizard-gemini-key"
                  className="inline-flex items-center gap-1.5 text-sm font-bold text-[var(--text-primary)]"
                >
                  <KeyRound className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                  {t("wizardGeminiKeyLabel")}
                </label>
                <a
                  href="https://aistudio.google.com/apikey"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex min-h-[44px] items-center gap-1 text-sm font-semibold text-[var(--info)] underline"
                >
                  {t("wizardGetFreeKey")}
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </a>
              </div>
              <div className="flex gap-2">
                <input
                  id="wizard-gemini-key"
                  type={showKey ? "text" : "password"}
                  value={voiceDraft.gemini_api_key}
                  onChange={(e) => {
                    userPickedBackendRef.current = true;
                    setVoiceDraft((prev) => ({ ...prev, gemini_api_key: e.target.value }));
                  }}
                  placeholder="AIza..."
                  className="dp-input min-h-[48px] flex-1 rounded-[2px] px-3.5 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => setShowKey((s) => !s)}
                  className="inline-flex min-h-[48px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 text-xs font-bold uppercase text-[var(--text-primary)] cursor-pointer"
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
          )}

          {/* Optional Local Offline AI */}
          <div>
            <button
              type="button"
              aria-expanded={showLocalOption && voiceDraft.backend === "local_llm"}
              onClick={() => {
                const next = !(showLocalOption && voiceDraft.backend === "local_llm");
                setShowLocalOption(next);
                if (next) {
                  selectBackend("local_llm");
                }
              }}
              className="inline-flex min-h-[44px] items-center gap-2 text-sm font-semibold text-[var(--text-secondary)] underline cursor-pointer"
            >
              <Cpu className="h-4 w-4" aria-hidden="true" />
              {t("wizardLocalToggle")}
            </button>

            {showLocalOption && voiceDraft.backend === "local_llm" && (
              <div className="dp-elevated mt-3 grid gap-3 rounded-none p-4 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="wizard-local-url"
                    className="dp-kicker block"
                  >
                    {t("voiceEndpointLabel")}
                  </label>
                  <input
                    id="wizard-local-url"
                    type="text"
                    value={voiceDraft.local_llm_base_url}
                    onChange={(e) =>
                      setVoiceDraft((prev) => ({ ...prev, local_llm_base_url: e.target.value }))
                    }
                    placeholder={config.vlm.base_url}
                    className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label
                    htmlFor="wizard-local-model"
                    className="dp-kicker block"
                  >
                    {t("voiceLocalModelLabel")}
                  </label>
                  <input
                    id="wizard-local-model"
                    type="text"
                    value={voiceDraft.local_llm_model}
                    onChange={(e) =>
                      setVoiceDraft((prev) => ({ ...prev, local_llm_model: e.target.value }))
                    }
                    placeholder={config.vlm.model}
                    className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                  />
                </div>
              </div>
            )}
          </div>

          {/* Simple Voice Output Picker */}
          <div className="max-w-sm">
            <label
              htmlFor="wizard-voice-output"
              className="block text-sm font-bold text-[var(--text-primary)]"
            >
              {t("wizardVoiceOutputLabel")}
            </label>
            {voiceDraft.backend === "gemini_live" ? (
              <select
                id="wizard-voice-output"
                value={voiceDraft.gemini_voice}
                onChange={(e) =>
                  setVoiceDraft((prev) => ({ ...prev, gemini_voice: e.target.value }))
                }
                className="dp-input mt-1.5 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
              >
                {["Puck", "Charon", "Kore", "Fenrir", "Aoede"].map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            ) : (
              <select
                id="wizard-voice-output"
                value={voiceDraft.tts_voice || "en-US-AvaMultilingualNeural"}
                onChange={(e) =>
                  setVoiceDraft((prev) => ({ ...prev, tts_voice: e.target.value }))
                }
                className="dp-input mt-1.5 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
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
            )}
          </div>
        </div>
      )}

      {/* STEP 2: Comfort & Safety */}
      {step === 2 && (
        <div className="mt-6 space-y-6">
          <div>
            <h2 className="font-display text-xl font-bold text-[var(--text-primary)]">
              {t("wizardStep2Title")}
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("wizardStep2Desc")}</p>
          </div>

          {/* Safety Mode */}
          <div role="group" aria-labelledby={safetyLabelId}>
            <span
              id={safetyLabelId}
              className="block text-sm font-bold text-[var(--text-primary)]"
            >
              {t("wizardSafetyChoiceLabel")}
            </span>
            <div className="mt-2 grid gap-3 sm:grid-cols-2">
              <button
                type="button"
                aria-pressed={safetyMode === "guide"}
                onClick={() => handleSafetySelect("guide")}
                className={`rounded-none border p-4 text-left transition cursor-pointer ${
                  safetyMode === "guide"
                    ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
                }`}
              >
                <div className="flex items-center gap-2 text-base font-bold text-[var(--text-primary)]">
                  <Shield className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
                  {t("modeGuide")}
                </div>
                <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("modeGuideDesc")}</p>
              </button>

              <button
                type="button"
                aria-pressed={safetyMode === "act"}
                onClick={() => handleSafetySelect("act")}
                className={`rounded-none border p-4 text-left transition cursor-pointer ${
                  safetyMode === "act"
                    ? "border-[var(--info)] border-l-4 bg-[var(--info-soft)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
                }`}
              >
                <div className="flex items-center gap-2 text-base font-bold text-[var(--text-primary)]">
                  <Zap className="h-5 w-5 text-[var(--info)]" aria-hidden="true" />
                  {t("modeAct")}
                </div>
                <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("modeActDesc")}</p>
              </button>
            </div>
          </div>

          {/* Talk Method */}
          <div role="group" aria-labelledby={talkLabelId}>
            <span
              id={talkLabelId}
              className="block text-sm font-bold text-[var(--text-primary)]"
            >
              {t("wizardTalkMethodLabel")}
            </span>
            <div className="mt-2 grid gap-3 sm:grid-cols-3">
              {(
                [
                  {
                    id: "toggle",
                    title: t("wizardTalkToggle"),
                    desc: t("wizardTalkToggleDesc"),
                  },
                  {
                    id: "continuous",
                    title: t("wizardTalkContinuous"),
                    desc: t("wizardTalkContinuousDesc"),
                  },
                  {
                    id: "push_to_talk",
                    title: t("wizardTalkPtt"),
                    desc: t("wizardTalkPttDesc"),
                  },
                ] as { id: VoiceActivationMode; title: string; desc: string }[]
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  aria-pressed={voiceDraft.activation_mode === opt.id}
                  onClick={() =>
                    setVoiceDraft((prev) => ({ ...prev, activation_mode: opt.id }))
                  }
                  className={`rounded-none border p-4 text-left transition cursor-pointer ${
                    voiceDraft.activation_mode === opt.id
                      ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-elevated)]"
                  }`}
                >
                  <div className="text-sm font-bold text-[var(--text-primary)]">{opt.title}</div>
                  <p className="mt-1 text-xs text-[var(--text-secondary)]">{opt.desc}</p>
                </button>
              ))}
            </div>
          </div>

          {/* Display Comfort */}
          <div className="dp-elevated rounded-none p-4">
            <span className="block text-sm font-bold text-[var(--text-primary)]">
              {t("wizardComfortLabel")}
            </span>
            <div className="mt-3 grid gap-4 sm:grid-cols-2">
              <div role="group" aria-labelledby={themeGroupId}>
                <span id={themeGroupId} className="dp-kicker block">
                  {t("themeLabel")}
                </span>
                <div className="mt-1.5 grid grid-cols-3 gap-1.5">
                  {(
                    [
                      { id: "light", label: t("themeLight") },
                      { id: "dark", label: t("themeDark") },
                      { id: "high-contrast", label: t("themeHighContrast") },
                    ] as { id: ThemeMode; label: string }[]
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      aria-pressed={theme === opt.id}
                      onClick={() => setTheme(opt.id)}
                      className={`min-h-[44px] rounded-[2px] border px-2 py-1.5 text-xs font-bold cursor-pointer ${
                        theme === opt.id
                          ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)]"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div role="group" aria-labelledby={sizeGroupId}>
                <span id={sizeGroupId} className="dp-kicker block">
                  {t("textSizeLabel")}
                </span>
                <div className="mt-1.5 grid grid-cols-3 gap-1.5">
                  {(
                    [
                      { id: "normal", label: t("textNormal") },
                      { id: "large", label: t("textLarge") },
                      { id: "xlarge", label: t("textXlarge") },
                    ] as { id: FontScale; label: string }[]
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      aria-pressed={fontScale === opt.id}
                      onClick={() => setFontScale(opt.id)}
                      className={`min-h-[44px] rounded-[2px] border px-2 py-1.5 text-xs font-bold cursor-pointer ${
                        fontScale === opt.id
                          ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)]"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* STEP 3: Quick Sound Check & Go */}
      {step === 3 && (
        <div className="mt-6 space-y-5">
          <div>
            <h2 className="font-display text-xl font-bold text-[var(--text-primary)]">
              {t("wizardStep3Title")}
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("wizardStep3Desc")}</p>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            {[
              {
                label: t("wizardReadinessBrain"),
                ok: brainReady,
                status: brainReady ? t("wizardStatusReady") : t("wizardStatusNeedsAttention"),
              },
              {
                label: t("wizardReadinessMic"),
                ok: micReady,
                status: micReady ? t("wizardStatusReady") : t("wizardStatusOptional"),
              },
              {
                label: t("wizardReadinessVoice"),
                ok: ttsReady,
                status: ttsReady ? t("wizardStatusReady") : t("wizardStatusNeedsAttention"),
              },
              {
                label: t("wizardReadinessScreen"),
                ok: ocrReady,
                status: ocrReady ? t("wizardStatusReady") : t("wizardStatusOptional"),
              },
            ].map((item) => (
              <div
                key={item.label}
                className={`flex items-center justify-between rounded-none border border-l-4 p-4 ${
                  item.ok
                    ? "border-[var(--success-border)] bg-[var(--success-soft)]"
                    : "border-[var(--warn-border)] bg-[var(--warn-soft)]"
                }`}
              >
                <div className="flex items-center gap-3">
                  {item.ok ? (
                    <CheckCircle2 className="h-5 w-5 shrink-0 text-[var(--success)]" aria-hidden="true" />
                  ) : (
                    <AlertTriangle className="h-5 w-5 shrink-0 text-[var(--warn)]" aria-hidden="true" />
                  )}
                  <span className="text-sm font-bold text-[var(--text-primary)]">{item.label}</span>
                </div>
                <span className="font-mono text-xs font-bold uppercase text-[var(--text-primary)]">
                  {item.status}
                </span>
              </div>
            ))}
          </div>

          <div className="dp-elevated flex flex-wrap items-center justify-between gap-3 rounded-none p-4">
            <button
              type="button"
              onClick={() => void handleTestAudio()}
              className="inline-flex min-h-[48px] items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] hover:border-[var(--accent)] cursor-pointer"
            >
              <Volume2 className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              {t("wizardTestSound")}
            </button>

            <div role="status" aria-live="polite" className="text-sm font-medium text-[var(--text-secondary)]">
              {audioTestMsg || (
                <span className="inline-flex items-center gap-1.5">
                  <Mic className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                  {t("wizardSafetyTip")}
                </span>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Footer Navigation */}
      <div className="mt-7 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-5">
        <div>
          {step > 1 && (
            <button
              type="button"
              onClick={() => setStep((s) => (s === 3 ? 2 : 1))}
              className="inline-flex min-h-[48px] items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
            >
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              {t("wizardBack")}
            </button>
          )}
        </div>

        <div className="flex items-center gap-3">
          {step < 3 ? (
            <button
              type="button"
              onClick={() => setStep((s) => (s === 1 ? 2 : 3))}
              className="inline-flex min-h-[48px] items-center gap-2 rounded-[2px] bg-[var(--accent)] px-6 py-2.5 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] hover:bg-[var(--accent-hover)] cursor-pointer"
            >
              <span>{t("wizardNext")}</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : (
            <button
              type="button"
              disabled={finishing}
              onClick={() => void handleFinish()}
              className="inline-flex min-h-[52px] items-center gap-2 rounded-[2px] bg-[var(--accent)] px-6 py-3 text-sm font-bold uppercase tracking-wide text-[var(--accent-fg)] hover:bg-[var(--accent-hover)] disabled:opacity-60 cursor-pointer"
            >
              <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
              <span>{finishing ? t("wizardFinishing") : t("wizardFinish")}</span>
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
