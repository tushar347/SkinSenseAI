"use client";

/**
 * Bangla and English, from two JSON dictionaries.
 *
 * Three decisions worth knowing about:
 *
 * 1. **The dictionaries are exactly two levels deep** — `section.key`. That is
 *    what makes the key type below cheap for the compiler to compute, and
 *    `scripts/check-i18n.mjs` fails the build if a third level ever appears, so
 *    the constraint cannot rot silently.
 *
 * 2. **A missing key cannot ship.** The same script fails the build when the two
 *    dictionaries disagree about which keys exist, when a value is empty, when a
 *    `{placeholder}` is present in one language and absent in the other, and when
 *    a page calls `t()` with a key that is not in `en.json`. The runtime fallback
 *    below is belt and braces for a dictionary loaded from somewhere other than
 *    this repository — it is not the mechanism.
 *
 * 3. **The first render is always English.** Reading the stored preference has
 *    to happen after mount, because the server has no way to know it and
 *    rendering one language on the server and another on the client is a
 *    hydration mismatch. The cost is that a Bangla speaker sees English for one
 *    frame. The alternative — guessing from `Accept-Language` — would need a
 *    middleware and a cookie, which is a lot of machinery for one frame.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import en from "../i18n/en.json";
import bn from "../i18n/bn.json";

export type Lang = "en" | "bn";

const DICTIONARIES: Record<Lang, Record<string, Record<string, string>>> = {
  en: en as unknown as Record<string, Record<string, string>>,
  bn: bn as unknown as Record<string, Record<string, string>>,
};

/** Sections whose keys begin with `_` are annotations and are never looked up. */
type Section = Exclude<keyof typeof en, `_${string}`>;

/** Every valid `t()` argument, computed from `en.json` rather than declared. */
export type TranslationKey = {
  [S in Section]: `${S & string}.${keyof (typeof en)[S] & string}`;
}[Section];

const STORAGE_KEY = "skinsense.lang";

/** The language a first-time visitor gets. */
const DEFAULT_LANG: Lang = "en";

function isLang(value: unknown): value is Lang {
  return value === "en" || value === "bn";
}

/**
 * Read the stored preference.
 *
 * This is a UI preference, not a credential, so `localStorage` is the right place
 * for it — the reason the tokens moved out of `localStorage` was that JavaScript
 * could read them, and nobody is harmed by JavaScript reading which language
 * somebody prefers.
 */
function storedLang(): Lang {
  if (typeof window === "undefined") return DEFAULT_LANG;
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (isLang(saved)) return saved;
  } catch {
    // Private browsing can make localStorage throw on read. A preference is not
    // worth an error boundary.
  }
  // No stored choice: follow the browser, but only for `bn`. Anything else gets
  // English, because a Bangla UI for somebody who reads Hindi would be a guess.
  if (typeof navigator !== "undefined") {
    const preferred = navigator.language?.slice(0, 2).toLowerCase();
    if (preferred === "bn") return "bn";
  }
  return DEFAULT_LANG;
}

/** Replace `{name}` with a value. Unknown placeholders are left alone. */
function interpolate(text: string, vars?: Record<string, string | number>): string {
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) =>
    Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : whole,
  );
}

type I18n = {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: TranslationKey, vars?: Record<string, string | number>) => string;
  /** True when the active dictionary is machine-translated and unreviewed. */
  needsReview: boolean;
};

const I18nContext = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  // `DEFAULT_LANG` rather than `storedLang()`: the server render must match the
  // first client render. See note 3 at the top of this file.
  const [lang, setLangState] = useState<Lang>(DEFAULT_LANG);

  useEffect(() => {
    const saved = storedLang();
    if (saved !== DEFAULT_LANG) setLangState(saved);
  }, []);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // See `storedLang`.
    }
  }, []);

  // Keep the document's `lang` attribute in step. Screen readers pick their voice
  // from it, and without this a Bangla page is read out by a Bangla-unaware voice.
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const t = useCallback(
    (key: TranslationKey, vars?: Record<string, string | number>) => {
      const [section, name] = key.split(".") as [string, string];
      const active = DICTIONARIES[lang]?.[section]?.[name];
      if (typeof active === "string") return interpolate(active, vars);
      // The build check should make this unreachable. It exists so that a
      // dictionary from somewhere other than this repository degrades to English
      // rather than to a blank space.
      const fallback = DICTIONARIES.en?.[section]?.[name];
      if (typeof fallback === "string") return interpolate(fallback, vars);
      return key;
    },
    [lang],
  );

  const value = useMemo<I18n>(
    () => ({ lang, setLang, t, needsReview: lang === "bn" }),
    [lang, setLang, t],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/**
 * The translation function.
 *
 * Throws outside a provider rather than returning a function that quietly
 * returns keys. A page rendered outside the provider is a wiring mistake, and a
 * page full of `scan.title` strings is a worse way to find out than a stack
 * trace.
 */
export function useI18n(): I18n {
  const value = useContext(I18nContext);
  if (value === null) {
    throw new Error("useI18n() was called outside <I18nProvider>.");
  }
  return value;
}

/**
 * A convenience for the many components that only need `t`.
 */
export function useT() {
  return useI18n().t;
}

/**
 * The language toggle.
 *
 * The label is the language you are switching **to**, written in that language,
 * which is the convention a reader can act on without already understanding the
 * current one. `lang` on the element tells a screen reader to pronounce it in
 * the right voice.
 */
export function LanguageToggle({ className = "" }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  const next: Lang = lang === "en" ? "bn" : "en";
  return (
    <button
      type="button"
      className={`chip ${className}`.trim()}
      lang={next}
      aria-label={t("meta.switchToAria")}
      onClick={() => setLang(next)}
    >
      {t("meta.switchTo")}
    </button>
  );
}
