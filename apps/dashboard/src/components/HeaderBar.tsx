import { useEffect, useId, useRef, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Eye,
  OctagonAlert,
  RotateCcw,
  Shield,
  SlidersHorizontal,
  Sparkles,
  WifiOff,
  Zap,
} from "lucide-react";
import {
  useAccessibility,
  type FontScale,
  type ThemeMode,
} from "../contexts/AccessibilityContext";
import type { CompanionState, SafetyMode, SafetySnapshot } from "../types/deskpilot";

interface HeaderBarProps {
  wsConnected: boolean;
  safety: SafetySnapshot | null;
  companion: CompanionState | null;
  onModeChange: (mode: SafetyMode) => void;
  onToggleCompanion: (enabled: boolean) => void;
  onKillSwitch: () => void;
  onResetKillSwitch: () => void;
  onOpenWizard: () => void;
}

export function HeaderBar({
  wsConnected,
  safety,
  companion,
  onModeChange,
  onToggleCompanion,
  onKillSwitch,
  onResetKillSwitch,
  onOpenWizard,
}: HeaderBarProps) {
  const {
    theme,
    fontScale,
    locale,
    reducedMotion,
    setTheme,
    setFontScale,
    setLocale,
    setReducedMotion,
    t,
  } = useAccessibility();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const popoverId = useId();
  const dialogTitleId = useId();
  const themeLabelId = useId();
  const sizeLabelId = useId();
  const langLabelId = useId();

  const mode = safety?.mode ?? "guide";
  const killed = safety?.killed ?? false;
  const companionEnabled = companion?.enabled ?? true;

  useEffect(() => {
    if (!menuOpen) return;

    const focusTimer = window.setTimeout(() => {
      const firstFocusable = dialogRef.current?.querySelector<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      (firstFocusable ?? dialogRef.current)?.focus();
    }, 0);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setMenuOpen(false);
        buttonRef.current?.focus();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), input:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
          )
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onPointerDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onPointerDown);
    };
  }, [menuOpen]);

  return (
    <header className="relative z-40 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
        {/* Brand & plain status */}
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[2px] border border-[var(--text-primary)] bg-[var(--accent)] text-[var(--accent-fg)]">
            <Eye className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="font-display text-xl font-bold tracking-tight text-[var(--text-primary)]">
                {t("appName")}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-[2px] border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider ${
                  killed
                    ? "border-[var(--danger-border)] bg-[var(--danger-soft)] text-[var(--danger-text)]"
                    : wsConnected
                      ? "border-[var(--success-border)] bg-[var(--success-soft)] text-[var(--success-text)]"
                      : "border-[var(--warn-border)] bg-[var(--warn-soft)] text-[var(--warn-text)]"
                }`}
              >
                {wsConnected && !killed ? (
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <WifiOff className="h-3 w-3" aria-hidden="true" />
                )}
                <span>
                  {killed
                    ? t("statusStopped")
                    : wsConnected
                      ? t("statusConnected")
                      : t("statusReconnecting")}
                </span>
              </span>
            </div>
            <p className="text-xs text-[var(--text-muted)]">{t("appTagline")}</p>
          </div>
        </div>

        {/* Primary Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Guide vs Hands-Free Mode */}
          <div
            role="group"
            aria-label={t("safetySectionTitle")}
            className="inline-flex rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-0.5"
          >
            <button
              type="button"
              aria-pressed={mode === "guide"}
              onClick={() => onModeChange("guide")}
              className={`inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] px-3 py-2 text-xs font-bold uppercase tracking-wide transition cursor-pointer ${
                mode === "guide"
                  ? "bg-[var(--accent)] text-[var(--accent-fg)]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Shield className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("modeGuide")}</span>
            </button>
            <button
              type="button"
              aria-pressed={mode === "act"}
              onClick={() => onModeChange("act")}
              className={`inline-flex min-h-[44px] items-center gap-1.5 rounded-[2px] px-3 py-2 text-xs font-bold uppercase tracking-wide transition cursor-pointer ${
                mode === "act"
                  ? "bg-[var(--info)] text-[var(--info-fg)]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Zap className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("modeAct")}</span>
            </button>
          </div>

          {/* Display & Accessibility Popover */}
          <div className="relative" ref={menuRef}>
            <button
              ref={buttonRef}
              type="button"
              aria-expanded={menuOpen}
              aria-controls={popoverId}
              aria-haspopup="dialog"
              onClick={() => setMenuOpen((o) => !o)}
              className={`inline-flex min-h-[44px] items-center gap-2 rounded-[2px] border px-3.5 py-2 text-xs font-bold uppercase tracking-wide transition cursor-pointer ${
                menuOpen
                  ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:border-[var(--border-strong)]"
              }`}
            >
              <SlidersHorizontal className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("displayA11yButton")}</span>
            </button>

            {menuOpen && (
              <div
                ref={dialogRef}
                id={popoverId}
                role="dialog"
                aria-labelledby={dialogTitleId}
                tabIndex={-1}
                className="dp-surface fixed inset-x-3 top-4 z-50 max-h-[calc(100vh-2rem)] overflow-y-auto rounded-none border-2 border-[var(--border-strong)] p-4 md:absolute md:inset-x-auto md:right-0 md:top-full md:mt-2 md:max-h-[80vh] md:w-80"
              >
                <h2
                  id={dialogTitleId}
                  className="font-display border-b border-[var(--border-subtle)] pb-2 text-base font-bold text-[var(--text-primary)]"
                >
                  {t("displayA11yTitle")}
                </h2>

                {/* Theme */}
                <div className="mt-3" role="group" aria-labelledby={themeLabelId}>
                  <span id={themeLabelId} className="dp-kicker block">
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
                        className={`min-h-[44px] rounded-[2px] border px-2 py-1.5 text-xs font-bold transition cursor-pointer ${
                          theme === opt.id
                            ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                            : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Text Size */}
                <div className="mt-3" role="group" aria-labelledby={sizeLabelId}>
                  <span id={sizeLabelId} className="dp-kicker block">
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
                        className={`min-h-[44px] rounded-[2px] border px-2 py-1.5 text-xs font-bold transition cursor-pointer ${
                          fontScale === opt.id
                            ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                            : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Language */}
                <div className="mt-3" role="group" aria-labelledby={langLabelId}>
                  <span id={langLabelId} className="dp-kicker block">
                    {t("languageLabel")}
                  </span>
                  <div className="mt-1.5 grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      aria-pressed={locale === "en"}
                      onClick={() => setLocale("en")}
                      className={`min-h-[44px] rounded-[2px] border px-2.5 py-1.5 text-xs font-bold transition cursor-pointer ${
                        locale === "en"
                          ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                      }`}
                    >
                      English (EN)
                    </button>
                    <button
                      type="button"
                      aria-pressed={locale === "el"}
                      onClick={() => setLocale("el")}
                      className={`min-h-[44px] rounded-[2px] border px-2.5 py-1.5 text-xs font-bold transition cursor-pointer ${
                        locale === "el"
                          ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]"
                          : "border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                      }`}
                    >
                      Ελληνικά (ΕΛ)
                    </button>
                  </div>
                </div>

                {/* Toggles */}
                <div className="mt-3 space-y-2 border-t border-[var(--border-subtle)] pt-3">
                  <label className="flex min-h-[44px] cursor-pointer items-center justify-between gap-2 text-xs font-semibold text-[var(--text-primary)]">
                    <span>{t("reducedMotionLabel")}</span>
                    <input
                      type="checkbox"
                      checked={reducedMotion}
                      onChange={(e) => setReducedMotion(e.target.checked)}
                      className="h-5 w-5 accent-[var(--accent)]"
                    />
                  </label>

                  <button
                    type="button"
                    aria-pressed={companionEnabled}
                    onClick={() => onToggleCompanion(!companionEnabled)}
                    className="flex min-h-[44px] w-full items-center justify-between gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)] cursor-pointer"
                  >
                    <span className="inline-flex items-center gap-2">
                      <Bot className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                      {t("floatingOrbLabel")}
                    </span>
                    <span className="rounded-[2px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-primary)]">
                      {companionEnabled ? t("orbVisible") : t("orbHidden")}
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenWizard();
                    }}
                    className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-[2px] bg-[var(--accent)] px-3 py-2 text-xs font-bold uppercase tracking-wide text-[var(--accent-fg)] cursor-pointer hover:bg-[var(--accent-hover)]"
                  >
                    <Sparkles className="h-4 w-4" aria-hidden="true" />
                    {t("runSetupWizard")}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Emergency Stop */}
          {killed ? (
            <button
              type="button"
              onClick={onResetKillSwitch}
              className="inline-flex min-h-[44px] items-center gap-2 rounded-[2px] bg-[var(--danger)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--danger-fg)] transition hover:bg-[var(--danger-hover)] cursor-pointer"
            >
              <RotateCcw className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("resumeDeskpilot")}</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={onKillSwitch}
              title={t("emergencyStopTitle")}
              className="inline-flex min-h-[44px] items-center gap-2 rounded-[2px] border-2 border-[var(--danger-border)] bg-[var(--danger-soft)] px-3.5 py-2 text-xs font-bold uppercase tracking-wide text-[var(--danger-text)] transition hover:bg-[var(--danger)] hover:text-[var(--danger-fg)] cursor-pointer"
            >
              <OctagonAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("emergencyStop")}</span>
            </button>
          )}
        </div>
      </div>

      {/* High-visibility Kill-Switch Banner inside header landmark */}
      {killed && (
        <div
          role="alert"
          className="border-t border-[var(--danger-border)] bg-[var(--danger)] text-[var(--danger-fg)]"
        >
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
            <div className="flex items-start gap-3">
              <OctagonAlert className="mt-0.5 h-6 w-6 shrink-0" aria-hidden="true" />
              <div>
                <p className="text-sm font-bold">{t("killBannerTitle")}</p>
                <p className="text-xs opacity-95">{t("killBannerDesc")}</p>
              </div>
            </div>
            <button
              type="button"
              onClick={onResetKillSwitch}
              className="inline-flex min-h-[44px] items-center gap-2 rounded-[2px] border border-[var(--border-subtle)] bg-[var(--danger-banner-btn-bg)] px-4 py-2 text-xs font-bold uppercase tracking-wide text-[var(--danger-banner-btn-fg)] cursor-pointer"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              {t("resumeDeskpilot")}
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
