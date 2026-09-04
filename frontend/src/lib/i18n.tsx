"use client";

// ---------------------------------------------------------------------------
// Lightweight client-side i18n
// ---------------------------------------------------------------------------
// The app is fully client-rendered (see layout.tsx), so a context-based
// dictionary is a better fit than next-intl's [locale] routing. The chosen
// locale is a per-browser UI preference, persisted to localStorage under the
// `nexus-` prefix like the sidebar/dark-mode prefs, and mirrored onto
// <html lang> / <html dir> so Arabic flips the whole interface to RTL.
//
// t(key) resolves against the active locale, then falls back to English, then
// to the key itself — so a string that hasn't been translated yet still
// renders (in English) instead of breaking.
// ---------------------------------------------------------------------------

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import { en } from "./locales/en";
import { fr } from "./locales/fr";
import { es } from "./locales/es";
import { de } from "./locales/de";
import { ar } from "./locales/ar";

export type Locale = "en" | "fr" | "es" | "de" | "ar";

export interface LocaleMeta {
  code: Locale;
  /** Endonym — the language's own name, always shown in that language. */
  label: string;
  /** English name, for aria/tooltips. */
  english: string;
  dir: "ltr" | "rtl";
  flag: string;
}

export const LOCALES: LocaleMeta[] = [
  { code: "en", label: "English", english: "English", dir: "ltr", flag: "🇬🇧" },
  { code: "fr", label: "Français", english: "French", dir: "ltr", flag: "🇫🇷" },
  { code: "es", label: "Español", english: "Spanish", dir: "ltr", flag: "🇪🇸" },
  { code: "de", label: "Deutsch", english: "German", dir: "ltr", flag: "🇩🇪" },
  { code: "ar", label: "العربية", english: "Arabic", dir: "rtl", flag: "🇸🇦" },
];

const STORAGE_KEY = "nexus-locale";

type Dict = Record<string, string>;

// Dictionaries live in per-locale files under ./locales to keep this module
// focused on the runtime. English is the source of truth and the fallback.
const DICTS: Record<Locale, Dict> = { en, fr, es, de, ar };

export function localeMeta(code: Locale): LocaleMeta {
  return LOCALES.find((l) => l.code === code) ?? LOCALES[0];
}

function interpolate(template: string, vars?: Record<string, string | number>): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (_, k) =>
    k in vars ? String(vars[k]) : `{${k}}`,
  );
}

export type TFunc = (key: string, vars?: Record<string, string | number>) => string;

interface I18nValue {
  locale: Locale;
  setLocale: (l: Locale) => void;
  t: TFunc;
  dir: "ltr" | "rtl";
}

const I18nContext = createContext<I18nValue | null>(null);

function isLocale(v: string | null): v is Locale {
  return !!v && LOCALES.some((l) => l.code === v);
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>("en");

  // Restore the saved locale after mount (same flash-tolerant pattern the
  // layout uses for dark mode). SSR always renders English.
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (isLocale(saved)) setLocaleState(saved);
    } catch {
      /* localStorage unavailable — stay on English */
    }
  }, []);

  // Mirror the active locale onto <html> so the browser and CSS logical
  // properties (ps-/pe-/start-/end-) resolve RTL correctly for Arabic.
  useEffect(() => {
    const meta = localeMeta(locale);
    document.documentElement.lang = locale;
    document.documentElement.dir = meta.dir;
  }, [locale]);

  const setLocale = useCallback((l: Locale) => {
    setLocaleState(l);
    try {
      localStorage.setItem(STORAGE_KEY, l);
    } catch {
      /* ignore persistence failure */
    }
  }, []);

  const t = useCallback<TFunc>(
    (key, vars) => {
      const table = DICTS[locale] ?? en;
      const template = table[key] ?? en[key] ?? key;
      return interpolate(template, vars);
    },
    [locale],
  );

  const value = useMemo<I18nValue>(
    () => ({ locale, setLocale, t, dir: localeMeta(locale).dir }),
    [locale, setLocale, t],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    throw new Error("useI18n must be used within an I18nProvider");
  }
  return ctx;
}
