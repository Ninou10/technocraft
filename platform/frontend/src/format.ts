import { getLang } from "./i18n";

const loc = () => (getLang() === "fr" ? "fr-FR" : "en-US");
const intFmt = () => new Intl.NumberFormat(loc(), { maximumFractionDigits: 0 });
const dec1Fmt = () => new Intl.NumberFormat(loc(), { maximumFractionDigits: 1, minimumFractionDigits: 1 });

export const fmtInt = (n: number | null | undefined) => (n === null || n === undefined ? "–" : intFmt().format(n));

export function fmtDzd(n: number | null | undefined): string {
  if (n === null || n === undefined) return "–";
  if (Math.abs(n) >= 1e6) return `${dec1Fmt().format(n / 1e6)} M DZD`;
  if (Math.abs(n) >= 1e4) return `${intFmt().format(n / 1e3)} k DZD`;
  return `${intFmt().format(n)} DZD`;
}

/** Return a number with a fixed number of decimals in the platform locale (scores, per-day averages). */
export const fmtNum = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined ? "–" : new Intl.NumberFormat(loc(), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);

export function fmtPct(r: number | null | undefined, digits = 1): string {
  if (r === null || r === undefined) return "–";
  const s = (r * 100).toFixed(digits);
  return getLang() === "fr" ? `${s.replace(".", ",")} %` : `${s}%`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return d.toLocaleDateString(getLang() === "fr" ? "fr-FR" : "en-GB", { day: "2-digit", month: "short" });
}

export function fmtPeriod(start: string, end: string): string {
  return start === end ? fmtDate(start) : `${fmtDate(start)} – ${fmtDate(end)}`;
}

export function fmtDateTime(s: string | null | undefined): string {
  if (!s) return "–";
  const d = new Date(s.endsWith("Z") || s.includes("+") ? s : `${s}Z`);
  return d.toLocaleString(getLang() === "fr" ? "fr-FR" : "en-GB");
}

/** Time of day (HH:MM:SS) of a server timestamp. */
export function fmtTime(s: string | null | undefined): string {
  if (!s) return "–";
  const d = new Date(s.endsWith("Z") || s.includes("+") ? s : `${s}Z`);
  return d.toLocaleTimeString(getLang() === "fr" ? "fr-FR" : "en-GB");
}

export function change(current: number, previous: number): number | null {
  return previous ? (current - previous) / previous : null;
}

export function fmtIndicator(v: number | null, unit: string): string {
  if (v === null || v === undefined) return "–";
  if (unit === "rate") return fmtPct(v);
  if (unit === "dzd") return fmtDzd(v);
  if (unit === "hours") return `${dec1Fmt().format(v)} h`;
  return dec1Fmt().format(v).replace(/[.,]0$/, "");
}