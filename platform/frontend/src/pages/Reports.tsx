import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useAuth, useFilters } from "../context";
import { fmtDateTime, fmtDzd, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { ClusterList, Incident, ReportContent, ReportSection, ReportSummary } from "../types";

type ReportLang = "en" | "fr";

async function downloadExcel(id: number) {
  const blob = await api<Blob>(`/reports/${id}/excel`);
  const url = URL.createObjectURL(blob);
  Object.assign(document.createElement("a"), { href: url, download: `report_${id}.xlsx` }).click();
  URL.revokeObjectURL(url);
}

export default function Reports() {
  const { filters } = useFilters();
  const { user } = useAuth();
  const nav = useNavigate();
  const archive = useApi<ReportSummary[]>("/reports");
  // clusters of detected anomalies that share a pattern (AI engine clustering model, re-run on every request)
  const causes = useApi<ClusterList>(`/clusters${query({ start: filters.start, end: filters.end, category: filters.category })}`,
    { topics: ["scores"], start: filters.start, end: filters.end, category: filters.category });
  const [picked, setPicked] = useState<string>("");
  const [busy, setBusy] = useState<"" | "excel" | "pdf">("");
  const [error, setError] = useState<string | null>(null);
  const items = causes.data?.items ?? [];
  const selected = picked && items.some((i) => i.id === picked) ? picked : items[0]?.id || "";

  async function download(format: "excel" | "pdf") {
    if (!selected) return;
    setBusy(format);
    setError(null);
    try {
      const scope = { start: filters.start || undefined, end: filters.end || undefined, category: filters.category || undefined };
      const body = { kind: "cluster", cluster_id: selected, ...scope };
      const { id } = await api<{ id: number }>("/reports", { method: "POST", body: JSON.stringify(body) });
      if (format === "excel") {
        await downloadExcel(id);
        archive.reload();
      } else {
        nav(`/reports/${id}?print=1`);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function remove(id: number) {
    if (!confirm(t("Delete this report snapshot? This cannot be undone."))) return;
    await api(`/reports/${id}/delete`, { method: "POST" });
    archive.reload();
  }

  return (
    <div>
      <PageHeader title={t("Reports")}
        subtitle={t("Anomalies that share a pattern are grouped by the clustering model. Pick a group, read its summary, then download its detailed report.")} />

      <Card title={t("Root causes in this period")}>
        {causes.error ? <ErrorBox message={causes.error} onRetry={causes.reload} /> : !causes.data ? <Loading /> : (<>
          {items.length === 0 && <Empty text={t("No group of anomalies with a shared pattern in this period: every anomaly is specific to one merchant.")} />}
          <div className="cause-list" role="radiogroup" aria-label={t("Root causes in this period")}>
            {items.map((i) => (
              <label key={i.id} className={`cause-row ${selected === i.id ? "picked" : ""}`}>
                <input type="radio" name="cause" checked={selected === i.id} onChange={() => setPicked(i.id)} />
                <div className="cause-body">
                  <div className="cause-title"><Badge level={i.criticality} /> <strong>{i.title}</strong></div>
                  <div className="small">{i.summary}</div>
                  <div className="cause-chips">
                    {i.shared.map((x) => <span key={x.label} className="chip">{x.label}: <strong>{x.value}</strong></span>)}
                  </div>
                  <div className="small muted">
                    {fmtPeriod(i.start, i.end)} · {t("{n} merchants", { n: i.n_merchants })}
                    {i.payments_at_risk > 0 && <> · {t("{v} at risk", { v: fmtDzd(i.payments_at_risk) })}</>}
                    {i.unusual_value > 0 && <> · {t("{v} unusual", { v: fmtDzd(i.unusual_value) })}</>}
                    {" · "}{i.owner}
                  </div>
                </div>
              </label>
            ))}
          </div>
          {causes.data.summary.single > 0 && (
            <p className="small muted cause-note">{t("{n} other anomalies are specific to one merchant and share no pattern: they are handled one by one on the Anomalies page.", { n: causes.data.summary.single })}</p>
          )}
          {items.length > 0 && (
            <div className="download-bar">
              <button className="btn btn-primary" disabled={!!busy} onClick={() => download("pdf")}>{busy === "pdf" ? t("Generating…") : t("Download report (PDF)")}</button>
              <button className="btn" disabled={!!busy} onClick={() => download("excel")}>{busy === "excel" ? t("Generating…") : t("Download report (Excel)")}</button>
            </div>
          )}
          {error && <div className="form-error">{error}</div>}
        </>)}
      </Card>

      <details className="card saved-reports">
        <summary>{t("Saved reports ({n})", { n: archive.data?.length ?? 0 })}</summary>
        {archive.error ? <ErrorBox message={archive.error} onRetry={archive.reload} /> : !archive.data ? <Loading /> : archive.data.length === 0 ?
          <Empty text={t("No report yet. Download one above.")} /> : (
          <table className="table table-hover">
            <thead><tr><th>{t("Report")}</th><th>{t("Period")}</th><th>{t("Generated")}</th><th /></tr></thead>
            <tbody>
              {archive.data.map((r) => (
                <tr key={r.id} onClick={() => nav(`/reports/${r.id}`)}>
                  <td><strong>{r.title}</strong> <span className="muted small">{r.lang === "fr" ? "FR" : "EN"}</span></td>
                  <td>{fmtPeriod(r.scope.start, r.scope.end)}{r.scope.category && <span className="muted"> · {t(r.scope.category)}</span>}</td>
                  <td className="muted">{fmtDateTime(r.created_at)} · {r.created_by}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <button className="btn btn-ghost" onClick={() => downloadExcel(r.id)}>Excel</button>
                    <button className="btn btn-ghost" onClick={() => nav(`/reports/${r.id}?print=1`)}>PDF</button>
                    {user?.role === "admin" && <button className="btn btn-ghost" onClick={() => remove(r.id)}>{t("Delete")}</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </details>
    </div>
  );
}
const MONTHS: Record<ReportLang, string[]> = {
  en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  fr: ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."],
};
const L = {
  en: {
    brand: "SATIM · Payment Anomaly Intelligence", period: "Period", category: "Category", data: "Data",
    generated: "Generated", by: "by", snapshot: "snapshot", summary: "Summary", figures: "Key figures",
    multi: "Incidents affecting several merchants", incident: "Incident", none: "None in this period.",
    isolated: "Merchant-specific incidents", merchants: "merchant(s)", mdays: "merchant-day(s)",
    cMerchant: "Merchant", cCategory: "Category", cDays: "Days", cAnomaly: "Anomaly", cRisk: "At risk", cIncident: "Incident",
    cPeriod: "Period", cLevel: "Level", cOwner: "Owner · first step", unusual: "unusual", method: "Method", limits: "Limits",
    f: { transactions: "Payments", accepted_value: "Accepted value", rejection_rate: "Rejection rate", active_merchants: "Active merchants",
      merchant_days: "Merchant-days monitored", anomalous_merchant_days: "Anomalous merchant-days", incidents: "Incidents",
      payments_at_risk: "Payments at risk" },
    cf: { merchants: "Merchants affected", anomalies: "Anomalies", merchant_days: "Merchant-days",
      payments_at_risk: "Payments at risk", unusual_value: "Unusual value" },
  },
  fr: {
    brand: "SATIM · Intelligence des anomalies de paiement", period: "Période", category: "Catégorie", data: "Données",
    generated: "Généré le", by: "par", snapshot: "instantané", summary: "Synthèse", figures: "Chiffres clés",
    multi: "Incidents touchant plusieurs commerçants", incident: "Incident", none: "Aucun sur cette période.",
    isolated: "Incidents propres à un commerçant", merchants: "commerçant(s)", mdays: "jour(s)-commerçant",
    cMerchant: "Commerçant", cCategory: "Catégorie", cDays: "Jours", cAnomaly: "Anomalie", cRisk: "À risque", cIncident: "Incident",
    cPeriod: "Période", cLevel: "Niveau", cOwner: "Responsable · première action", unusual: "inhabituel", method: "Méthode",
    limits: "Limites",
    f: { transactions: "Paiements", accepted_value: "Valeur acceptée", rejection_rate: "Taux de refus", active_merchants: "Commerçants actifs",
      merchant_days: "Jours-commerçant surveillés", anomalous_merchant_days: "Jours-commerçant anormaux", incidents: "Incidents",
      payments_at_risk: "Paiements à risque" },
    cf: { merchants: "Commerçants touchés", anomalies: "Anomalies", merchant_days: "Jours-commerçant",
      payments_at_risk: "Paiements à risque", unusual_value: "Valeur inhabituelle" },
  },
};
const FIGURE_KIND: Record<string, "int" | "dzd" | "pct"> = {
  transactions: "int", accepted_value: "dzd", rejection_rate: "pct", active_merchants: "int", merchant_days: "int",
  anomalous_merchant_days: "int", incidents: "int", payments_at_risk: "dzd",
};
// a cluster report has its own key figures (backend cluster_report.report)
const CLUSTER_FIGURE_KIND: Record<string, "int" | "dzd" | "pct"> = {
  merchants: "int", anomalies: "int", merchant_days: "int", payments_at_risk: "dzd", unusual_value: "dzd",
};

function fmt(lang: ReportLang) {
  const n = (v: number, d = 0) => {
    if (v === null || v === undefined || !Number.isFinite(v)) return "–";
    const s = v.toFixed(d).replace(/\B(?=(\d{3})+(?!\d))/g, lang === "fr" ? " " : ",");
    return lang === "fr" ? s.replace(".", ",") : s;
  };
  const date = (iso: string) => {
    const [y, m, d] = iso.split("-");
    return `${d} ${MONTHS[lang][Number(m) - 1]} ${y}`;
  };
  return {
    int: (v: number) => n(v),
    dzd: (v: number) => (v === null || v === undefined || !Number.isFinite(v) ? "–"
      : `${v.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, " ")} DZD`),
    pct: (v: number) => (v === null || v === undefined || !Number.isFinite(v) ? "–"
      : lang === "fr" ? `${n(v * 100, 2)} %` : `${n(v * 100, 2)}%`),
    date,
    span: (a: string, b: string) => (a === b ? date(a) : `${date(a)} – ${date(b)}`),
  };
}

function IncidentSection({ i, n, lang }: { i: Incident; n: number; lang: ReportLang }) {
  const t = i.text!;
  const l = L[lang];
  const f = fmt(lang);
  return (
    <section className="doc-incident">
      <h3>{n}. {i.title} <Badge level={i.criticality} label={i.criticality_label} /></h3>
      <p className="muted small">{f.span(i.start, i.end)} · {i.n_merchants} {l.merchants} · {i.n_merchant_days} {l.mdays}</p>
      <p>{t.what}</p>
      <p>{t.pattern}</p>
      {t.channel && <p>{t.channel}</p>}
      {t.impact && <p>{t.impact}</p>}
      {t.near_misses && <p>{t.near_misses}</p>}
      {i.merchants && i.merchants.length > 1 && (
        <table className="table doc-table">
          <thead><tr><th>{l.cMerchant}</th><th>{l.cCategory}</th><th>{l.cDays}</th><th>{l.cAnomaly}</th><th className="num">{l.cRisk}</th></tr></thead>
          <tbody>
            {i.merchants.map((m) => (
              <tr key={m.merchant_id}><td>{m.merchant_id}</td><td>{m.category}</td><td>{m.dates.map(f.date).join(", ")}</td>
                <td>{m.anomaly_types.join(", ")}</td><td className="num">{m.payments_at_risk ? f.dzd(m.payments_at_risk) : "–"}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="doc-action">{t.action}</p>
    </section>
  );
}

/** One section of a cluster report (backend report_templates.py): heading, sentences, bullets, optional table. */
function ClusterSection({ s }: { s: ReportSection }) {
  return (
    <section className={`doc-section doc-${s.key}`}>
      <h2>{s.title}</h2>
      {s.paragraphs.map((p) => <p key={p}>{p}</p>)}
      {s.bullets.length > 0 && <ul>{s.bullets.map((b) => <li key={b}>{b}</li>)}</ul>}
      {s.table && (
        <table className="table doc-table">
          <thead><tr>{s.table.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{s.table.rows.map((r) => <tr key={r[0]}>{r.map((v, k) => <td key={k}>{v}</td>)}</tr>)}</tbody>
        </table>
      )}
    </section>
  );
}

export function ReportView() {
  const { id = "" } = useParams();
  const { data, error, reload } = useApi<ReportContent>(`/reports/${encodeURIComponent(id)}`);
  const [params, setParams] = useSearchParams();
  useEffect(() => {
    if (!data || params.get("print") !== "1") return;
    setParams({}, { replace: true });
    const timer = setTimeout(() => window.print(), 300);
    return () => clearTimeout(timer);
  }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const lang: ReportLang = data.lang === "fr" ? "fr" : "en";
  const l = L[lang];
  const f = fmt(lang);
  const c = lang === "fr" ? " :" : ":";
  const incidents = data.kind === "period" ? data.incidents ?? [] : data.kind === "incident" ? [data.incident!] : [];
  return (
    <div>
      <div className="no-print">
        <div className="crumbs"><Link to="/reports">{t("Reports")}</Link> / #{data.id}</div>
        <div className="page-actions" style={{ marginBottom: 16 }}>
          <button className="btn btn-primary" onClick={() => window.print()}>{t("Download PDF")}</button>
          <button className="btn" onClick={() => downloadExcel(data.id)}>{t("Download Excel")}</button>
        </div>
      </div>
      <article className="report-doc" lang={lang}>
        <header className="doc-head">
          <div className="doc-brand">{l.brand}</div>
          <h1>{data.title}</h1>
          <div className="doc-meta">
            <span>{l.period}{c} <strong>{f.span(data.period.start, data.period.end)}</strong></span>
            {data.category && <span>{l.category}{c} <strong>{data.category}</strong></span>}
            <span>{l.data}{c} <strong>{data.dataset}</strong></span>
            <span>{l.generated} {new Date(data.generated_at).toLocaleString(lang === "fr" ? "fr-FR" : "en-GB")} {l.by} <strong>{data.created_by}</strong></span>
            <span>#{data.id} ({l.snapshot})</span>
          </div>
        </header>

        {data.key_figures && (() => {
          const cluster = data.kind === "cluster";
          const kinds = cluster ? CLUSTER_FIGURE_KIND : FIGURE_KIND;
          const labels: Record<string, string> = cluster ? l.cf : l.f;
          return (
            <section>
              <h2>{l.figures}</h2>
              <div className="doc-figures">
                {Object.entries(kinds).filter(([k]) => data.key_figures![k] !== undefined && !(cluster && !data.key_figures![k])).map(([k, kind]) => (
                  <div key={k}><div className="muted small">{labels[k]}</div><strong>{f[kind](data.key_figures![k])}</strong></div>
                ))}
              </div>
            </section>
          );
        })()}
        {data.kind === "cluster" && (data.sections ?? []).map((sec) => <ClusterSection key={sec.key} s={sec} />)}
        {data.kind !== "cluster" && data.summary && <section><h2>{l.summary}</h2><ul>{data.summary.map((s) => <li key={s}>{s}</li>)}</ul></section>}
        {data.kind !== "cluster" && <section>
          <h2>{data.kind === "period" ? l.multi : l.incident}</h2>
          {incidents.length === 0 ? <p className="muted">{l.none}</p> :
            incidents.map((i, n) => <IncidentSection key={i.id} i={i} n={n + 1} lang={lang} />)}
        </section>}
        {data.isolated && (
          <section>
            <h2>{l.isolated} ({data.isolated.length})</h2>
            {data.isolated.length === 0 ? <p className="muted">{l.none}</p> : (
              <table className="table doc-table">
                <thead><tr><th>{l.cIncident}</th><th>{l.cPeriod}</th><th>{l.cLevel}</th><th className="num">{l.cRisk}</th><th>{l.cOwner}</th></tr></thead>
                <tbody>
                  {data.isolated.map((i) => (
                    <tr key={i.id}>
                      <td>{i.title}<div className="muted small">{i.merchants?.[0]?.explanation}</div></td>
                      <td>{f.span(i.start, i.end)}</td><td><Badge level={i.criticality} label={i.criticality_label} /></td>
                      <td className="num">{i.payments_at_risk ? f.dzd(i.payments_at_risk) : i.unusual_value ? `${f.dzd(i.unusual_value)} ${l.unusual}` : "–"}</td>
                      <td className="small">{i.owner}{c} {i.first_step}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        )}
        <section className="doc-small">
          {data.method && <><h2>{l.method}</h2><ul>{data.method.map((m) => <li key={m}>{m}</li>)}</ul></>}
          <h2>{l.limits}</h2><ul>{data.limits.map((m) => <li key={m}>{m}</li>)}</ul>
        </section>
      </article>
    </div>
  );
}
