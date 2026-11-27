const int = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const dec1 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

export const fmtInt = (n: number | null | undefined) => (n === null || n === undefined ? "–" : int.format(n));

export function fmtDzd(n: number | null | undefined): string {
  if (n === null || n === undefined) return "–";
  if (Math.abs(n) >= 1e6) return `${dec1.format(n / 1e6)} M DZD`;
  if (Math.abs(n) >= 1e4) return `${int.format(n / 1e3)} k DZD`;
  return `${int.format(n)} DZD`;
}

export const fmtPct = (r: number | null | undefined, digits = 1) =>
  r === null || r === undefined ? "–" : `${(r * 100).toFixed(digits)}%`;

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
}

export function fmtPeriod(start: string, end: string): string {
  return start === end ? fmtDate(start) : `${fmtDate(start)} – ${fmtDate(end)}`;
}

export function change(current: number, previous: number): number | null {
  return previous ? (current - previous) / previous : null;
}

export function fmtIndicator(v: number | null, unit: string): string {
  if (v === null || v === undefined) return "–";
  if (unit === "rate") return fmtPct(v);
  if (unit === "dzd") return fmtDzd(v);
  if (unit === "hours") return `${dec1.format(v)} h`;
  return dec1.format(v).replace(/\.0$/, "");
}
