import { ReactNode } from "react";
import { fmtInt, fmtPct } from "../format";
import { t } from "../i18n";

export function Card({ title, actions, children, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

// Severity is shown as icon + text + colour, never colour alone (colour-blind operators; SATIM red is also the brand).
// CRITICAL has no icon: its solid fill and its text already make it unmistakable.
const LEVEL_ICON: Record<string, string> = { HIGH: "▲", MEDIUM: "●", LOW: "○" };

export function Badge({ level, label }: { level: string | null | undefined; label?: string }) {
  if (!level) return <span className="badge badge-normal">{label || t("Normal")}</span>;
  const icon = LEVEL_ICON[level.toUpperCase()];
  return (
    <span className={`badge badge-${level.toLowerCase()}`}>
      {icon && <span className="badge-icon" aria-hidden="true">{icon}</span>}
      {label || t(level.charAt(0) + level.slice(1).toLowerCase())}
    </span>
  );
}

/** Tiny neutral trend line for KPI tiles (Stitch design: grey, never red). */
export function Sparkline({ values, width = 88, height = 28 }: { values: number[]; width?: number; height?: number }) {
  const v = values.filter((x) => Number.isFinite(x));
  if (v.length < 2) return null;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * width},${height - 2 - ((x - lo) / span) * (height - 4)}`).join(" ");
  return (
    <svg className="spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Kpi({ label, value, delta, deltaKind = "pct", hint, invert = false, onClick, spark }: {
  label: string; value: string; delta?: number | null; deltaKind?: "pct" | "pts"; hint?: string; invert?: boolean; onClick?: () => void;
  spark?: number[];
}) {
  let deltaEl = null;
  if (delta !== undefined && delta !== null && isFinite(delta)) {
    const up = delta > 0;
    const bad = invert ? up : !up;
    const pts = (delta * 100).toFixed(2);
    const text = deltaKind === "pts" ? `${up ? "+" : ""}${t("{n} pts", { n: pts })}` : `${up ? "+" : ""}${fmtPct(delta)}`;
    deltaEl = <span className={`kpi-delta ${Math.abs(delta) < 1e-9 ? "" : bad ? "neg" : "pos"}`}>{text}</span>;
  }
  return (
    <div className={`kpi ${onClick ? "clickable" : ""}`} onClick={onClick} role={onClick ? "button" : undefined}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-row"><div className="kpi-value">{value}</div>{spark && <Sparkline values={spark} />}</div>
      <div className="kpi-foot">
        {deltaEl}
        {hint && <span className="kpi-hint">{hint}</span>}
      </div>
    </div>
  );
}

export function Loading({ text }: { text?: string }) {
  return <div className="state">{text ?? t("Loading…")}</div>;
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state state-error">
      {message}
      {onRetry && (
        <button className="btn btn-link" onClick={onRetry}>
          {t("Retry")}
        </button>
      )}
    </div>
  );
}

export function Empty({ text }: { text: string }) {
  return <div className="state">{text}</div>;
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="pagination">
      <span>
        {t("{range} of {total}", { range: total === 0 ? "0" : `${(page - 1) * pageSize + 1}–${Math.min(page * pageSize, total)}`, total: fmtInt(total) })}
      </span>
      <button className="btn" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        {t("Previous")}
      </button>
      <button className="btn" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        {t("Next")}
      </button>
    </div>
  );
}

export function Bar({ value, max, alert = false }: { value: number; max: number; alert?: boolean }) {
  return (
    <div className={`bar ${alert ? "bar-alert" : ""}`}>
      <div className="bar-fill" style={{ width: `${max ? Math.max(2, (value / max) * 100) : 0}%` }} />
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}
