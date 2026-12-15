import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { TRANSLATIONS, type Locale, type TranslationKey } from "../i18n/translations";

export type ThemeMode = "dark" | "light" | "high-contrast";
export type FontScale = "normal" | "large" | "xlarge";

interface AccessibilityPrefs {
  theme: ThemeMode;
  fontScale: FontScale;
  locale: Locale;
  reducedMotion: boolean;
}

interface AccessibilityContextValue extends AccessibilityPrefs {
  setTheme: (theme: ThemeMode) => void;
  setFontScale: (scale: FontScale) => void;
  setLocale: (locale: Locale) => void;
  setReducedMotion: (reduced: boolean) => void;
  t: (key: TranslationKey, vars?: Record<string, string | number>) => string;
}

const STORAGE_KEY = "deskpilot_a11y_prefs_v2";

function loadInitialPrefs(): AccessibilityPrefs {
  const defaultLocale: Locale =
    typeof navigator !== "undefined" && navigator.language?.toLowerCase().startsWith("el")
      ? "el"
      : "en";
  const defaultReduced =
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
      ? true
      : false;

  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<AccessibilityPrefs>;
      return {
        theme:
          parsed.theme === "light" || parsed.theme === "high-contrast" || parsed.theme === "dark"
            ? parsed.theme
            : "dark",
        fontScale:
          parsed.fontScale === "large" || parsed.fontScale === "xlarge" || parsed.fontScale === "normal"
            ? parsed.fontScale
            : "normal",
        locale: parsed.locale === "el" || parsed.locale === "en" ? parsed.locale : defaultLocale,
        reducedMotion:
          typeof parsed.reducedMotion === "boolean" ? parsed.reducedMotion : defaultReduced,
      };
    }
  } catch {
    // ignore storage errors
  }

  return {
    theme: "light",
    fontScale: "normal",
    locale: defaultLocale,
    reducedMotion: defaultReduced,
  };
}

const AccessibilityContext = createContext<AccessibilityContextValue | null>(null);

export function AccessibilityProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<AccessibilityPrefs>(loadInitialPrefs);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-theme", prefs.theme);
    root.setAttribute("data-font-scale", prefs.fontScale);
    root.setAttribute("data-reduced-motion", prefs.reducedMotion ? "true" : "false");
    root.setAttribute("lang", prefs.locale);
    document.title = TRANSLATIONS[prefs.locale]?.appTitle ?? TRANSLATIONS.en.appTitle;
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      // ignore storage errors
    }
  }, [prefs]);

  const t = (key: TranslationKey, vars?: Record<string, string | number>): string => {
    const dict = TRANSLATIONS[prefs.locale] ?? TRANSLATIONS.en;
    let text: string = dict[key] ?? TRANSLATIONS.en[key] ?? key;
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        text = text.replace(`{${k}}`, String(v));
      }
    }
    return text;
  };

  return (
    <AccessibilityContext.Provider
      value={{
        ...prefs,
        setTheme: (theme) => setPrefs((p) => ({ ...p, theme })),
        setFontScale: (fontScale) => setPrefs((p) => ({ ...p, fontScale })),
        setLocale: (locale) => setPrefs((p) => ({ ...p, locale })),
        setReducedMotion: (reducedMotion) => setPrefs((p) => ({ ...p, reducedMotion })),
        t,
      }}
    >
      {children}
    </AccessibilityContext.Provider>
  );
}

export function useAccessibility(): AccessibilityContextValue {
  const ctx = useContext(AccessibilityContext);
  if (!ctx) {
    throw new Error("useAccessibility must be used inside AccessibilityProvider");
  }
  return ctx;
}
