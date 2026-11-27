// Real-time analysis in the browser: one small poll of /api/live/status; each component subscribes only to the
// changes that concern ITS data (topics + period + merchant + category). A component re-renders and re-fetches only
// when such a change arrives; every other component on the page, and every other page, is left alone.
import { useSyncExternalStore } from "react";
import { api } from "./api";

export type Topic = "tx" | "scores" | "meta";
export type Change = { v: number; at: string; topics: (Topic | "all")[]; dates: [string, string] | null;
  merchants: string[] | null; categories: string[] | null };
export type LiveStatus = {
  configured: boolean; enabled: boolean; base_dataset: string | null; live_rows_shown: boolean; interval_seconds: number; busy: boolean; next_check_at: string | null;
  version: number; changes: Change[]; rows_total: number; rejected_total: number; data_clock: string | null;
  open_day: string | null; open_day_transactions: number; closed_through: string | null;
  last_check_at: string | null; last_data_at: string | null; last_error: string; last_fetch_id: number;
};
/** What a component shows: the topics it reads, and optionally its period, merchant and category. */
export type Scope = { topics: Topic[]; start?: string; end?: string; merchant?: string; category?: string };

let status: LiveStatus | null = null;
let raw = "";
const listeners = new Set<() => void>();
let timer: number | undefined;
let running = false;

function publish(next: LiveStatus) {
  const text = JSON.stringify(next);
  if (text === raw) return; // nothing new: nobody is notified, nothing re-renders
  raw = text;
  status = next;
  listeners.forEach((fn) => fn());
}

async function poll() {
  window.clearTimeout(timer);
  try {
    publish(await api<LiveStatus>("/live/status"));
  } catch {
    /* offline or signed out: keep the last status */
  }
  if (!running) return;
  // the browser only checks a version number; data is downloaded only when something on screen changed
  const every = status?.enabled ? Math.min(Math.max(status.interval_seconds / 2, 3), 15) : 30;
  timer = window.setTimeout(poll, every * 1000);
}

export function startLive(): () => void {
  running = true;
  poll();
  return () => {
    running = false;
    window.clearTimeout(timer);
  };
}

/** Check now (after saving the settings, "Fetch now", ...). */
export const checkLive = () => { if (running) poll(); };

function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function concerns(c: Change, s: Scope): boolean {
  if (!c.topics.includes("all") && !s.topics.some((t) => c.topics.includes(t))) return false;
  if (c.dates && ((s.start && c.dates[1] < s.start) || (s.end && c.dates[0] > s.end))) return false;
  if (c.merchants && s.merchant && !c.merchants.includes(s.merchant)) return false;
  if (c.categories && s.category && !c.categories.includes(s.category)) return false;
  return true;
}

/** Version of the last change concerning `scope` (0 when none): a number, so React re-renders only when it moves. */
export function useLiveVersion(scope: Scope | undefined): number {
  return useSyncExternalStore(subscribe, () => {
    if (!scope || !status) return 0;
    for (let i = status.changes.length - 1; i >= 0; i--) if (concerns(status.changes[i], scope)) return status.changes[i].v;
    return 0;
  });
}

/** Any value derived from the status (the component re-renders only when that value changes). */
export function useLive<T>(select: (s: LiveStatus | null) => T): T {
  return useSyncExternalStore(subscribe, () => select(status));
}
