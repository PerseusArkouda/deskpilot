import { useEffect, useId, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  Download,
  ExternalLink,
  Languages,
  RefreshCw,
  Save,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useAccessibility } from "../contexts/AccessibilityContext";
import type {
  DeskPilotConfig,
  GroundingTemplate,
  OcrInfo,
  ProviderPreset,
  VLMTestResult,
} from "../types/deskpilot";

interface VlmSettingsProps {
  config: DeskPilotConfig;
  onConfigSaved: (cfg: DeskPilotConfig) => void;
}

export function VlmSettings({ config, onConfigSaved }: VlmSettingsProps) {
  const { t } = useAccessibility();
  const [draft, setDraft] = useState<DeskPilotConfig>(config);
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [templates, setTemplates] = useState<GroundingTemplate[]>([]);
  const [ocrInfo, setOcrInfo] = useState<OcrInfo | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [testResult, setTestResult] = useState<VLMTestResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [ocrNotice, setOcrNotice] = useState<{ text: string; isError: boolean } | null>(null);
  const [notice, setNotice] = useState<{ text: string; isError: boolean } | null>(null);
  const dirtyRef = useRef(false);
  const presetGroupId = useId();

  useEffect(() => {
    if (!dirtyRef.current) {
      setDraft(config);
    }
  }, [config]);

  useEffect(() => {
    let active = true;
    void api
      .getVlmPresets()
      .then((res) => {
        if (!active) return;
        setPresets(res.providers);
        setTemplates(res.templates);
      })
      .catch(() => {});
    void api
      .getOcrInfo()
      .then((info) => {
        if (active) setOcrInfo(info);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const updateDraft = (updater: (prev: DeskPilotConfig) => DeskPilotConfig) => {
    dirtyRef.current = true;
    setDraft(updater);
  };

  const applyPreset = (p: ProviderPreset) => {
    updateDraft((prev) => ({
      ...prev,
      vlm: {
        ...prev.vlm,
        provider_preset: p.id,
        base_url: p.base_url,
        model: p.default_model || prev.vlm.model,
      },
    }));
  };

  const handleSave = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const saved = await api.saveConfig(draft);
      dirtyRef.current = false;
      onConfigSaved(saved);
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

  const handleTest = async () => {
    setTesting(true);
    setNotice(null);
    try {
      const saved = await api.saveConfig(draft);
      dirtyRef.current = false;
      onConfigSaved(saved);
      const res = await api.testVlm();
      setTestResult(res);
      if (res.available_models.length > 0) {
        setModels(res.available_models);
      }
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    } finally {
      setTesting(false);
    }
  };

  const handleFetchModels = async () => {
    setNotice(null);
    try {
      await api.saveConfig(draft);
      const res = await api.listVlmModels();
      if (res.ok) {
        setModels(res.models);
        setNotice({
          text: t("vlmModelsFound", { count: res.models.length }),
          isError: false,
        });
      } else {
        setNotice({
          text: res.error || t("vlmModelsError"),
          isError: true,
        });
      }
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    }
  };

  const handleRefreshOcr = async () => {
    setOcrNotice(null);
    try {
      const info = await api.refreshOcrInfo();
      setOcrInfo(info);
      setOcrNotice({
        text:
          info.available_languages.length > 0
            ? info.available_languages.join(", ")
            : t("ocrNoPacksYet"),
        isError: false,
      });
    } catch (err) {
      setOcrNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    }
  };

  const handleOpenOsLanguageSettings = async () => {
    setOcrNotice(null);
    try {
      const res = await api.openLanguageSettings();
      setOcrNotice({ text: res.message, isError: false });
    } catch (err) {
      setOcrNotice({
        text: err instanceof Error ? err.message : String(err),
        isError: true,
      });
    }
  };

  const activePreset = presets.find((p) => p.id === draft.vlm.provider_preset);
  const activeTemplate = templates.find((tItem) => tItem.id === draft.vlm.grounding_template);
  const vlmEnabled = draft.vlm.enabled ?? true;

  return (
    <div className="space-y-5">
      {/* 1. Fast Native OCR (Primary & Zero-GPU) */}
      <section
        aria-labelledby="ocr-heading"
        className="dp-elevated space-y-4 rounded-none p-4 sm:p-5"
      >
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border-subtle)] pb-3">
          <div>
            <h2
              id="ocr-heading"
              className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]"
            >
              <Languages className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              {t("ocrSectionTitle")}
            </h2>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("ocrSectionDesc")}</p>
          </div>
          <span className="rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 font-mono text-xs font-semibold text-[var(--text-primary)]">
            {t("ocrEngineBadge")}: {ocrInfo ? ocrInfo.engine : "..."}
          </span>
        </div>

        <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-sm font-semibold text-[var(--text-primary)]">
          <input
            type="checkbox"
            checked={draft.perception.ocr_enabled}
            onChange={(e) =>
              updateDraft((prev) => ({
                ...prev,
                perception: { ...prev.perception, ocr_enabled: e.target.checked },
              }))
            }
            className="h-5 w-5 accent-[var(--accent)]"
          />
          {t("ocrEnableLabel")}
        </label>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="ocr-lang-profile" className="dp-kicker mb-1 block">
              {t("ocrLangProfile")}
            </label>
            <select
              id="ocr-lang-profile"
              value={
                draft.perception.ocr_language === "auto" ||
                (ocrInfo?.available_languages ?? []).includes(draft.perception.ocr_language)
                  ? draft.perception.ocr_language
                  : "__custom__"
              }
              onChange={(e) => {
                if (e.target.value !== "__custom__") {
                  updateDraft((prev) => ({
                    ...prev,
                    perception: { ...prev.perception, ocr_language: e.target.value },
                  }));
                }
              }}
              className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
            >
              <option value="auto">{t("ocrAutoProfile")}</option>
              {(ocrInfo?.available_languages ?? []).map((lang) => (
                <option key={lang} value={lang}>
                  {lang}
                </option>
              ))}
              {draft.perception.ocr_language !== "auto" &&
                !(ocrInfo?.available_languages ?? []).includes(draft.perception.ocr_language) && (
                  <option value="__custom__">{draft.perception.ocr_language}</option>
                )}
            </select>
          </div>

          <div>
            <label htmlFor="ocr-custom-tag" className="dp-kicker mb-1 block">
              {t("ocrCustomTag")}
            </label>
            <input
              id="ocr-custom-tag"
              value={draft.perception.ocr_language}
              onChange={(e) =>
                updateDraft((prev) => ({
                  ...prev,
                  perception: { ...prev.perception, ocr_language: e.target.value || "auto" },
                }))
              }
              placeholder="auto"
              className="dp-input min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleRefreshOcr()}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
          >
            <RefreshCw className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            {t("ocrRefreshLangs")}
          </button>
          <button
            type="button"
            onClick={() => void handleOpenOsLanguageSettings()}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--text-primary)] cursor-pointer"
          >
            <ExternalLink className="h-4 w-4 text-[var(--info)]" aria-hidden="true" />
            {t("ocrOpenOsSettings")}
          </button>
        </div>

        {ocrNotice && (
          <p
            role={ocrNotice.isError ? "alert" : "status"}
            aria-live={ocrNotice.isError ? "assertive" : "polite"}
            className={`text-xs font-semibold ${
              ocrNotice.isError ? "text-[var(--danger-text)]" : "text-[var(--info-text)]"
            }`}
          >
            {ocrNotice.text}
          </p>
        )}
      </section>

      {/* 2. Optional Local Vision AI */}
      <section aria-labelledby="vlm-heading" className="dp-elevated space-y-4 rounded-none p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="vlm-heading"
                className="font-display inline-flex items-center gap-2 text-xl font-bold text-[var(--text-primary)]"
              >
                <Cpu className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
                {t("vlmSectionTitle")}
              </h2>
              <span
                className={`rounded-[2px] border px-2 py-0.5 font-mono text-[11px] font-bold uppercase ${
                  vlmEnabled
                    ? "border-[var(--success-border)] bg-[var(--success-soft)] text-[var(--success-text)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)]"
                }`}
              >
                {vlmEnabled ? t("vlmEnabledBadge") : t("vlmDisabledBadge")}
              </span>
            </div>
            <p className="mt-1 text-sm text-[var(--text-secondary)]">{t("vlmSectionDesc")}</p>
          </div>

          <button
            type="button"
            aria-pressed={vlmEnabled}
            onClick={() => {
              const next = { ...draft, vlm: { ...draft.vlm, enabled: !vlmEnabled } };
              setDraft(next);
              void api
                .saveConfig(next)
                .then((saved) => {
                  dirtyRef.current = false;
                  onConfigSaved(saved);
                })
                .catch((err) =>
                  setNotice({
                    text: err instanceof Error ? err.message : String(err),
                    isError: true,
                  })
                );
            }}
            className={`min-h-[44px] rounded-[2px] px-4 py-2 text-xs font-bold uppercase tracking-wide transition cursor-pointer ${
              vlmEnabled
                ? "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)]"
                : "bg-[var(--accent)] text-[var(--accent-fg)]"
            }`}
          >
            {vlmEnabled ? t("vlmDisableBtn") : t("vlmEnableBtn")}
          </button>
        </div>

        {vlmEnabled && (
          <div className="space-y-4 border-t border-[var(--border-subtle)] pt-4">
            {/* Presets */}
            <div role="group" aria-labelledby={presetGroupId}>
              <span id={presetGroupId} className="dp-kicker block">
                {t("vlmProviderLabel")}
              </span>
              <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {presets.map((p) => {
                  const active = draft.vlm.provider_preset === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      aria-pressed={active}
                      onClick={() => applyPreset(p)}
                      className={`min-h-[44px] rounded-none border p-3 text-left transition cursor-pointer ${
                        active
                          ? "border-[var(--accent)] border-l-4 bg-[var(--accent-soft)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                      }`}
                    >
                      <div className="text-xs font-bold text-[var(--text-primary)]">{p.name}</div>
                      <div className="mt-1 break-all font-mono text-[11px] text-[var(--text-muted)]">
                        {p.base_url}
                      </div>
                    </button>
                  );
                })}
              </div>
              {activePreset?.notes && (
                <p className="mt-2 text-xs text-[var(--text-secondary)]">{activePreset.notes}</p>
              )}
            </div>

            {/* Endpoint & Model */}
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="vlm-base-url" className="dp-kicker block">
                  {t("vlmBaseUrlLabel")}
                </label>
                <input
                  id="vlm-base-url"
                  value={draft.vlm.base_url}
                  onChange={(e) =>
                    updateDraft((prev) => ({
                      ...prev,
                      vlm: { ...prev.vlm, base_url: e.target.value },
                    }))
                  }
                  className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                />
              </div>

              <div>
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor="vlm-model-id" className="dp-kicker block">
                    {t("vlmModelIdLabel")}
                  </label>
                  <button
                    type="button"
                    onClick={() => void handleFetchModels()}
                    className="inline-flex min-h-[44px] items-center gap-1 px-2 text-xs font-bold text-[var(--info)] underline cursor-pointer"
                  >
                    <Download className="h-3.5 w-3.5" aria-hidden="true" />
                    {t("vlmFetchModels")}
                  </button>
                </div>
                <input
                  id="vlm-model-id"
                  value={draft.vlm.model}
                  onChange={(e) =>
                    updateDraft((prev) => ({
                      ...prev,
                      vlm: { ...prev.vlm, model: e.target.value },
                    }))
                  }
                  className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                />
              </div>
            </div>

            {(models.length > 0 || (activePreset?.suggested_models.length ?? 0) > 0) && (
              <div className="flex flex-wrap gap-2">
                {(models.length > 0 ? models : activePreset?.suggested_models ?? []).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() =>
                      updateDraft((prev) => ({ ...prev, vlm: { ...prev.vlm, model: m } }))
                    }
                    className={`min-h-[44px] rounded-[2px] border px-3 py-1.5 font-mono text-xs cursor-pointer ${
                      draft.vlm.model === m
                        ? "border-[var(--accent)] bg-[var(--accent-soft)] font-bold text-[var(--text-primary)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            )}

            {/* Collapsible Advanced Grounding */}
            <div>
              <button
                type="button"
                aria-expanded={showAdvanced}
                onClick={() => setShowAdvanced((s) => !s)}
                className="inline-flex min-h-[44px] items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)] cursor-pointer"
              >
                <span>{t("vlmAdvancedToggle")}</span>
                {showAdvanced ? (
                  <ChevronUp className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-4 w-4" aria-hidden="true" />
                )}
              </button>

              {showAdvanced && (
                <div className="mt-3 grid gap-3 rounded-none border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="vlm-api-key" className="dp-kicker block">
                      {t("vlmApiKeyLabel")}
                    </label>
                    <input
                      id="vlm-api-key"
                      type="password"
                      value={draft.vlm.api_key}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          vlm: { ...prev.vlm, api_key: e.target.value },
                        }))
                      }
                      className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label htmlFor="vlm-timeout" className="dp-kicker block">
                      {t("vlmTimeoutLabel")}
                    </label>
                    <input
                      id="vlm-timeout"
                      type="number"
                      value={draft.vlm.timeout_s}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          vlm: { ...prev.vlm, timeout_s: Number(e.target.value) || 20 },
                        }))
                      }
                      className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                    />
                  </div>
                  <div>
                    <label htmlFor="vlm-template" className="dp-kicker block">
                      {t("vlmTemplateLabel")}
                    </label>
                    <select
                      id="vlm-template"
                      value={draft.vlm.grounding_template}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          vlm: { ...prev.vlm, grounding_template: e.target.value },
                        }))
                      }
                      className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 text-sm"
                    >
                      {templates.map((tpl) => (
                        <option key={tpl.id} value={tpl.id}>
                          {tpl.name} ({tpl.coordinate_mode})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="vlm-min-tree" className="dp-kicker block">
                      {t("vlmMinTreeLabel")}
                    </label>
                    <input
                      id="vlm-min-tree"
                      type="number"
                      value={draft.perception.min_tree_elements}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          perception: {
                            ...prev.perception,
                            min_tree_elements: Number(e.target.value) || 3,
                          },
                        }))
                      }
                      className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                    />
                  </div>
                  <div>
                    <label htmlFor="vlm-max-dim" className="dp-kicker block">
                      {t("vlmMaxDimLabel")}
                    </label>
                    <input
                      id="vlm-max-dim"
                      type="number"
                      value={draft.vlm.max_image_dim}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          vlm: { ...prev.vlm, max_image_dim: Number(e.target.value) || 1280 },
                        }))
                      }
                      className="dp-input mt-1 min-h-[44px] w-full rounded-[2px] px-3 py-2 font-mono text-sm"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="vlm-custom-prompt" className="dp-kicker block">
                      {t("vlmCustomPromptLabel")}
                    </label>
                    <textarea
                      id="vlm-custom-prompt"
                      rows={2}
                      value={draft.vlm.custom_system_prompt}
                      onChange={(e) =>
                        updateDraft((prev) => ({
                          ...prev,
                          vlm: { ...prev.vlm, custom_system_prompt: e.target.value },
                        }))
                      }
                      placeholder={activeTemplate?.system_prompt || ""}
                      className="dp-input mt-1 w-full rounded-[2px] px-3 py-2 text-sm"
                    />
                  </div>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={testing}
                onClick={() => void handleTest()}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] border border-[var(--info-border)] bg-[var(--info-soft)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--info-text)] disabled:opacity-60 cursor-pointer"
              >
                <Activity className="h-4 w-4" aria-hidden="true" />
                {testing ? t("vlmTesting") : t("vlmTestConn")}
              </button>
            </div>

            {testResult && (
              <div
                role="status"
                aria-live="polite"
                className={`flex items-start gap-2.5 rounded-none border border-l-4 p-3.5 text-xs ${
                  testResult.ok
                    ? "border-[var(--success-border)] bg-[var(--success-soft)] text-[var(--success-text)]"
                    : "border-[var(--danger-border)] bg-[var(--danger-soft)] text-[var(--danger-text)]"
                }`}
              >
                {testResult.ok ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                ) : (
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                <div>
                  <div className="font-bold">
                    {testResult.base_url} ({testResult.latency_ms} ms)
                  </div>
                  {testResult.error && <div className="mt-0.5">{testResult.error}</div>}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Save Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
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
  );
}
