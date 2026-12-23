import { createContext, use, useEffect, useMemo, useState, type ReactNode } from "react";
import { ar } from "@/locales/ar";
import { bn } from "@/locales/bn";
import { en, type Key, type WorkerKey } from "@/locales/en";
import { hi } from "@/locales/hi";
import { kn } from "@/locales/kn";
import { ml } from "@/locales/ml";
import { mr } from "@/locales/mr";
import { ta } from "@/locales/ta";
import { te } from "@/locales/te";

/** Each name is written in its own script. A person must be able to find it without English. */
export const LANGUAGES = {
  en: "English",
  kn: "ಕನ್ನಡ",
  ta: "தமிழ்",
  te: "తెలుగు",
  hi: "हिन्दी",
  ml: "മലയാളം",
  mr: "मराठी",
  bn: "বাংলা",
  ar: "العربية",
} as const;
export type Language = keyof typeof LANGUAGES;

/** Everything a worker sees is translated. Administration screens may fall back to English. */
export type Catalogue = Record<WorkerKey, string> & Partial<Record<Key, string>>;
const CATALOGUES: Record<Language, Catalogue> = { en, kn, ta, te, hi, ml, mr, bn, ar };

export type Values = Record<string, string | number>;
export type Translate = (key: Key, values?: Values) => string;

interface I18n {
  language: Language;
  dir: "ltr" | "rtl";
  setLanguage: (language: Language) => void;
  t: Translate;
}

const Context = createContext<I18n | null>(null);

export const isLanguage = (value: string): value is Language => value in LANGUAGES;
export const direction = (language: string) => (language === "ar" ? "rtl" : "ltr");

export function translate(language: Language, key: Key, values: Values = {}): string {
  const text = CATALOGUES[language][key] ?? en[key];
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => String(values[name] ?? whole));
}

/** The browser's own preference, so the first screen is already readable. */
function preferred(): Language {
  const asked = new URLSearchParams(globalThis.location.search).get("lang");
  for (const value of [asked, ...navigator.languages]) {
    const short = value?.split("-")[0] ?? "";
    if (isLanguage(short)) return short;
  }
  return "en";
}

export function I18nProvider({ children, initial }: { children: ReactNode; initial?: Language }) {
  const [language, setLanguage] = useState<Language>(() => initial ?? preferred());
  const dir = direction(language);
  useEffect(() => {
    document.documentElement.lang = language;
    document.documentElement.dir = dir;
  }, [language, dir]);
  const value = useMemo<I18n>(
    () => ({ language, dir, setLanguage, t: (key, values) => translate(language, key, values) }),
    [language, dir],
  );
  return <Context value={value}>{children}</Context>;
}

export function useI18n(): I18n {
  const value = use(Context);
  if (!value) throw new Error("I18nProvider is missing");
  return value;
}

/** Administration screens are English for now. Say so, or a screen reader mispronounces them. */
export function EnglishOnly({ children }: { children: ReactNode }) {
  const { language } = useI18n();
  return language === "en" ? <>{children}</> : <div lang="en" dir="ltr">{children}</div>;
}
