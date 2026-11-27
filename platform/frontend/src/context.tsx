import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, login as apiLogin, logout as apiLogout, refreshSession, setSessionLostHandler, User } from "./api";
import { startLive, useLiveVersion } from "./live";
import { Meta } from "./types";

type AuthState = { user: User | null; ready: boolean; signIn: (u: string, p: string) => Promise<void>; signOut: () => Promise<void> };
const AuthContext = createContext<AuthState>(null!);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setSessionLostHandler(() => setUser(null));
    refreshSession().then((u) => {
      setUser(u);
      setReady(true);
    });
  }, []);

  const signIn = useCallback(async (u: string, p: string) => setUser(await apiLogin(u, p)), []);
  const signOut = useCallback(async () => {
    await apiLogout();
    setUser(null);
  }, []);

  return <AuthContext.Provider value={{ user, ready, signIn, signOut }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);

export type Filters = { start: string; end: string; category: string; channel: string };
type FilterState = {
  meta: Meta | null;
  filters: Filters;
  setFilters: (f: Partial<Filters>) => void;
  resetPeriod: () => void;
  reloadMeta: () => void;
};
const FilterContext = createContext<FilterState>(null!);
const STORAGE_KEY = "satim.filters";

export function FilterProvider({ children }: { children: ReactNode }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [filters, setState] = useState<Filters>(() => {
    try {
      return { start: "", end: "", category: "", channel: "", ...JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "{}") };
    } catch {
      return { start: "", end: "", category: "", channel: "" };
    }
  });

  const metaText = useRef("");
  const reloadMeta = useCallback(() => {
    api<Meta>("/meta")
      .then((m) => {
        const text = JSON.stringify(m);
        if (text !== metaText.current) { // unchanged options: no re-render of the filter bar or the pages
          metaText.current = text;
          setMeta(m);
        }
      })
      .catch(() => setMeta(null));
  }, []);
  useEffect(reloadMeta, [reloadMeta]);
  useEffect(startLive, []);
  const metaVersion = useLiveVersion({ topics: ["meta"] });
  useEffect(() => { if (metaVersion) reloadMeta(); }, [metaVersion, reloadMeta]);

  const setFilters = useCallback((f: Partial<Filters>) => {
    setState((prev) => {
      const next = { ...prev, ...f };
      try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        /* storage unavailable */
      }
      return next;
    });
  }, []);
  const resetPeriod = useCallback(() => setFilters({ start: "", end: "" }), [setFilters]);

  return (
    <FilterContext.Provider value={{ meta, filters, setFilters, resetPeriod, reloadMeta }}>{children}</FilterContext.Provider>
  );
}

export const useFilters = () => useContext(FilterContext);
