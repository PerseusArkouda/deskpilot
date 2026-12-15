import { useEffect, useState } from "react";
import { Activity, CheckCircle2, Cpu, Download, ExternalLink, RefreshCw, Save, XCircle } from "lucide-react";
import { api } from "../api/client";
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
  const [draft, setDraft] = useState<DeskPilotConfig>(config);
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [templates, setTemplates] = useState<GroundingTemplate[]>([]);
  const [ocrInfo, setOcrInfo] = useState<OcrInfo | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [testResult, setTestResult] = useState<VLMTestResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setDraft(config);
  }, [config]);

  useEffect(() => {
    void api.getVlmPresets().then((res) => {
      setPresets(res.providers);
      setTemplates(res.templates);
    });
    void api.getOcrInfo().then(setOcrInfo).catch(() => {});
  }, []);

  const applyPreset = (p: ProviderPreset) => {
    setDraft((prev) => ({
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
      onConfigSaved(saved);
      setNotice("Settings saved.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setNotice(null);
    try {
      const saved = await api.saveConfig(draft);
      onConfigSaved(saved);
      const res = await api.testVlm();
      setTestResult(res);
      if (res.available_models.length > 0) {
        setModels(res.available_models);
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : String(err));
    } finally {
      setTesting(false);
    }
  };

  const handleFetchModels = async () => {
    await api.saveConfig(draft);
    const res = await api.listVlmModels();
    if (res.ok) {
      setModels(res.models);
      setNotice(`Fetched ${res.models.length} model(s) from endpoint.`);
    } else {
      setNotice(`Could not list models: ${res.error}`);
    }
  };

  const handleRefreshOcr = async () => {
    const info = await api.refreshOcrInfo();
    setOcrInfo(info);
    setNotice(
      info.available_languages.length > 0
        ? `Refreshed OCR languages: ${info.available_languages.join(", ")}`
        : "No OS OCR language packs detected yet."
    );
  };

  const handleOpenOsLanguageSettings = async () => {
    const res = await api.openLanguageSettings();
    setNotice(res.message);
  };

  const activePreset = presets.find((p) => p.id === draft.vlm.provider_preset);
  const activeTemplate = templates.find((t) => t.id === draft.vlm.grounding_template);

  return (
    <div className="space-y-4">
      {/* Provider Preset Cards */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-medium text-white">
          <Cpu className="h-4 w-4 text-emerald-400" />
          Runtime-Agnostic Local VLM Provider
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
          {presets.map((p) => {
            const active = draft.vlm.provider_preset === p.id;
            return (
              <button
                key={p.id}
                onClick={() => applyPreset(p)}
                className={`rounded-xl border p-3 text-left transition cursor-pointer ${
                  active
                    ? "border-emerald-500/60 bg-emerald-500/10"
                    : "border-slate-800 bg-slate-950/80 hover:border-slate-700"
                }`}
              >
                <div className="text-xs font-semibold text-white">{p.name}</div>
                <div className="mt-1 truncate font-mono text-[11px] text-slate-400">{p.base_url}</div>
              </button>
            );
          })}
        </div>
        {activePreset?.notes && (
          <p className="mt-3 text-xs text-slate-400">{activePreset.notes}</p>
        )}
      </div>

      {/* Endpoint & Model Configuration */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <h3 className="text-sm font-medium text-white">OpenAI-Compatible Endpoint</h3>

          <label className="block text-xs text-slate-300">
            Base URL (`/v1`)
            <input
              value={draft.vlm.base_url}
              onChange={(e) =>
                setDraft({ ...draft, vlm: { ...draft.vlm, base_url: e.target.value } })
              }
              className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
            />
          </label>

          <div>
            <div className="flex items-center justify-between text-xs text-slate-300">
              <span>Model ID</span>
              <button
                onClick={() => void handleFetchModels()}
                className="inline-flex items-center gap-1 text-[11px] text-cyan-300 hover:text-cyan-200 cursor-pointer"
              >
                <Download className="h-3 w-3" />
                Fetch Models
              </button>
            </div>
            <input
              value={draft.vlm.model}
              onChange={(e) => setDraft({ ...draft, vlm: { ...draft.vlm, model: e.target.value } })}
              className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
            />
            {(models.length > 0 || (activePreset?.suggested_models.length ?? 0) > 0) && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {(models.length > 0 ? models : activePreset?.suggested_models ?? []).map((m) => (
                  <button
                    key={m}
                    onClick={() => setDraft({ ...draft, vlm: { ...draft.vlm, model: m } })}
                    className={`rounded-md px-2 py-0.5 font-mono text-[11px] cursor-pointer ${
                      draft.vlm.model === m
                        ? "bg-emerald-500/25 text-emerald-200 ring-1 ring-emerald-500/40"
                        : "bg-slate-950 text-slate-400 ring-1 ring-slate-800 hover:text-slate-200"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs text-slate-300">
              API Key (optional)
              <input
                type="password"
                value={draft.vlm.api_key}
                onChange={(e) =>
                  setDraft({ ...draft, vlm: { ...draft.vlm, api_key: e.target.value } })
                }
                placeholder="Not needed locally"
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>
            <label className="block text-xs text-slate-300">
              Timeout (seconds)
              <input
                type="number"
                value={draft.vlm.timeout_s}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    vlm: { ...draft.vlm, timeout_s: Number(e.target.value) || 20 },
                  })
                }
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>
          </div>
        </div>

        {/* Grounding Template & Hybrid Fallback Thresholds */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <h3 className="text-sm font-medium text-white">Grounding Template & Hybrid Policy</h3>

          <label className="block text-xs text-slate-300">
            Prompt & Coordinate Template
            <select
              value={draft.vlm.grounding_template}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  vlm: { ...draft.vlm, grounding_template: e.target.value },
                })
              }
              className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-white focus:border-emerald-500 focus:outline-none"
            >
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.coordinate_mode})
                </option>
              ))}
            </select>
          </label>

          {activeTemplate && (
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-[11px] text-slate-400">
              <div className="font-semibold text-slate-300">Active System Prompt Preview</div>
              <p className="mt-1">{draft.vlm.custom_system_prompt || activeTemplate.system_prompt}</p>
            </div>
          )}

          <label className="block text-xs text-slate-300">
            Custom System Prompt Override (optional)
            <textarea
              rows={2}
              value={draft.vlm.custom_system_prompt}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  vlm: { ...draft.vlm, custom_system_prompt: e.target.value },
                })
              }
              placeholder="Leave blank to use selected template prompt"
              className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-white focus:border-emerald-500 focus:outline-none"
            />
          </label>

          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs text-slate-300">
              Min Tree Elements (Auto Fallback)
              <input
                type="number"
                value={draft.perception.min_tree_elements}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    perception: {
                      ...draft.perception,
                      min_tree_elements: Number(e.target.value) || 3,
                    },
                  })
                }
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
              />
            </label>
            <label className="block text-xs text-slate-300">
              Max Image Dimension (px)
              <input
                type="number"
                value={draft.vlm.max_image_dim}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    vlm: { ...draft.vlm, max_image_dim: Number(e.target.value) || 1280 },
                  })
                }
                className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
              />
            </label>
          </div>

          {/* Tier 1.5 Fast Local OCR */}
          <div className="space-y-2 rounded-lg border border-slate-800/80 bg-slate-950/60 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-200">
                <span>Tier 1.5 Fast Local OCR</span>
                <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
                  {ocrInfo ? `${ocrInfo.engine}${ocrInfo.available ? "" : " (unavailable)"}` : "detecting..."}
                </span>
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={draft.perception.ocr_enabled}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      perception: { ...draft.perception, ocr_enabled: e.target.checked },
                    })
                  }
                  className="accent-emerald-400"
                />
                Enable Fast Local OCR
              </label>
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="block text-[11px] text-slate-400">
                OCR Language Profile
                <select
                  value={
                    draft.perception.ocr_language === "auto" ||
                    (ocrInfo?.available_languages ?? []).includes(draft.perception.ocr_language)
                      ? draft.perception.ocr_language
                      : "__custom__"
                  }
                  onChange={(e) => {
                    if (e.target.value !== "__custom__") {
                      setDraft({
                        ...draft,
                        perception: { ...draft.perception, ocr_language: e.target.value },
                      });
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="auto">Auto (OS Profile)</option>
                  {(ocrInfo?.available_languages ?? []).map((lang) => (
                    <option key={lang} value={lang}>
                      {lang}
                    </option>
                  ))}
                  {draft.perception.ocr_language !== "auto" &&
                    !(ocrInfo?.available_languages ?? []).includes(draft.perception.ocr_language) && (
                      <option value="__custom__">Custom ({draft.perception.ocr_language})</option>
                    )}
                </select>
              </label>
              <label className="block text-[11px] text-slate-400">
                Custom Tag / Multi-Lang (e.g. el, en-US, eng+ell)
                <input
                  value={draft.perception.ocr_language}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      perception: { ...draft.perception, ocr_language: e.target.value || "auto" },
                    })
                  }
                  placeholder="auto"
                  className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white"
                />
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => void handleRefreshOcr()}
                className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-400 cursor-pointer"
              >
                <RefreshCw className="h-3 w-3 text-cyan-400" />
                Refresh Languages
              </button>
              <button
                type="button"
                onClick={() => void handleOpenOsLanguageSettings()}
                className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:border-emerald-400 cursor-pointer"
              >
                <ExternalLink className="h-3 w-3 text-emerald-400" />
                Open OS Language Settings
              </button>
            </div>
            <details className="rounded-md border border-slate-800/80 bg-slate-900/50 px-2.5 py-1.5 text-[11px] text-slate-300">
              <summary className="cursor-pointer font-medium text-cyan-300">
                How to install additional OCR languages (Windows / macOS / Linux)
              </summary>
              <ul className="mt-1.5 space-y-1 text-slate-400">
                <li>
                  <strong className="text-slate-200">Windows:</strong> Open{" "}
                  <em>Settings → Time &amp; language → Language &amp; region → Add a language</em> (with Basic Typing / OCR), then click{" "}
                  <strong>Refresh Languages</strong>.
                </li>
                <li>
                  <strong className="text-slate-200">macOS:</strong> Apple Vision supports major languages automatically. For unsupported scripts, install Tesseract via Homebrew:{" "}
                  <code className="text-slate-200">brew install tesseract tesseract-lang</code>.
                </li>
                <li>
                  <strong className="text-slate-200">Linux:</strong> Install Tesseract &amp; packs:{" "}
                  <code className="text-slate-200">sudo apt install tesseract-ocr tesseract-ocr-ell tesseract-ocr-deu</code>, then set e.g.{" "}
                  <code className="text-slate-200">eng+ell</code> above.
                </li>
              </ul>
            </details>
          </div>
        </div>
      </div>

      {/* Actions & Live Connection Result */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3">
        <div className="flex items-center gap-2">
          <button
            onClick={() => void handleTest()}
            disabled={testing}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-3.5 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50 cursor-pointer"
          >
            <Activity className={`h-3.5 w-3.5 ${testing ? "animate-pulse" : ""}`} />
            Test Connection & Latency
          </button>
          <button
            onClick={() => void handleSave()}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-50 cursor-pointer"
          >
            <Save className="h-3.5 w-3.5" />
            Save Settings
          </button>
        </div>

        {notice && <span className="text-xs text-slate-300">{notice}</span>}
      </div>

      {testResult && (
        <div
          className={`flex items-start gap-2.5 rounded-xl border p-3 text-xs ${
            testResult.ok
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
              : "border-red-500/40 bg-red-500/10 text-red-200"
          }`}
        >
          {testResult.ok ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
          ) : (
            <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
          )}
          <div>
            <div className="font-semibold">
              {testResult.ok
                ? `Connected to ${testResult.base_url} in ${testResult.latency_ms} ms`
                : `Connection failed (${testResult.base_url}, ${testResult.latency_ms} ms)`}
            </div>
            {testResult.error && <div className="mt-0.5">{testResult.error}</div>}
            {testResult.available_models.length > 0 && (
              <div className="mt-1 font-mono text-[11px]">
                Available models: {testResult.available_models.join(", ")}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
