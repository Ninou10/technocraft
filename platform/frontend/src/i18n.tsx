// Platform language (English / French): t() translates UI strings; the API receives the language via Accept-Language.
import { createContext, ReactNode, useCallback, useContext, useState } from "react";
import { FR } from "./fr";

export type Lang = "en" | "fr";
const KEY = "satim.lang";

function stored(): Lang {
  try {
    return localStorage.getItem(KEY) === "fr" ? "fr" : "en";
  } catch {
    return "en";
  }
}

let current: Lang = stored();
document.documentElement.lang = current;

export const getLang = (): Lang => current;

/** Return `s` in the platform language, with {name} placeholders filled from `vars`. */
export function t(s: string, vars?: Record<string, string | number>): string {
  const out = current === "fr" ? FR[s] ?? s : s;
  return vars ? out.replace(/\{(\w+)\}/g, (_: string, k: string) => String(vars[k] ?? "")) : out;
}

type LangState = { lang: Lang; setLang: (l: Lang) => void };
const LangContext = createContext<LangState>({ lang: current, setLang: () => undefined });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setState] = useState<Lang>(current);
  const setLang = useCallback((l: Lang) => {
    current = l;
    document.documentElement.lang = l;
    try {
      localStorage.setItem(KEY, l);
    } catch {
      /* storage unavailable: the choice lasts for this page only */
    }
    setState(l);
  }, []);
  return <LangContext.Provider value={{ lang, setLang }}>{children}</LangContext.Provider>;
}

export const useLang = () => useContext(LangContext);

export function LangSwitch() {
  const { lang, setLang } = useLang();
  return (
    <div className="lang-switch" role="group" aria-label={t("Language")} title={t("Language")}>
      <svg className="lang-icon" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z" />
      </svg>
      {(["en", "fr"] as Lang[]).map((l) => (
        <button key={l} type="button" className={l === lang ? "active" : ""} aria-pressed={l === lang} onClick={() => setLang(l)}>
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
