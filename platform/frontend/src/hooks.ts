import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Scope, useLiveVersion } from "./live";

/**
 * Fetch `path`. With `live`, re-fetch quietly when a real-time change concerns this data (see live.ts): no loading
 * state, and when the new answer is identical the component does not re-render at all.
 */
export function useApi<T>(path: string | null, live?: Scope) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  const version = useLiveVersion(live);
  const last = useRef<{ path: string | null; text: string }>({ path: null, text: "" });

  useEffect(() => {
    if (!path) return;
    let alive = true;
    const quiet = last.current.path === path; // same request again: a live change or a reload
    if (!quiet) {
      setLoading(true);
      setError(null);
    }
    api<T>(path)
      .then((d) => {
        if (!alive) return;
        const text = JSON.stringify(d);
        if (quiet && text === last.current.text) return;
        last.current = { path, text };
        setData(d);
        setError(null);
      })
      .catch((e: Error) => alive && !quiet && setError(e.message))
      .finally(() => alive && !quiet && setLoading(false));
    return () => {
      alive = false;
    };
  }, [path, tick, version]);

  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}
