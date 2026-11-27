import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate, fmtDzd, fmtInt, fmtNum, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Evidence, Incident, IncidentList } from "../types";

const KIND_LABEL: Record<string, string> = {
  channel: "Shared payment channel", category: "Shared merchant category", network: "Network-wide", isolated: "Single merchant",
};

/** Generate a report (in the platform language) and open it. */
export function useGenerateReport() {
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function generate(body: Record<string, string | undefined>) {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ id: number }>("/reports", { method: "POST", body: JSON.stringify(body) });
      nav(`/reports/${r.id}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { generate, busy, error };
}

export function EvidenceBars({ e }: { e: Evidence }) {
  const rows = [
    { label: t("Affected among merchants with this {f}", { f: e.feature }), value: e.affected_rate,
      note: t("{k} of {n}", { k: e.affected, n: e.population }), strong: true },
    ...(e.others ? [{ label: t("Affected among the other merchants"), value: e.others_rate ?? 0,
      note: t("{k} of {n}", { k: e.others_affected, n: e.others }), strong: false }] : []),
    { label: t("Usual share of merchants with an anomaly"), value: e.expected_rate, note: t("period average"), strong: false },
  ];
  return (
    <div className="evidence-bars">
      {rows.map((r) => (
        <div key={r.label} className="ev-row">
          <div className="ev-label">{r.label}</div>
          <div className="ev-track"><div className={`ev-fill ${r.strong ? "strong" : ""}`} style={{ width: `${Math.max(r.value * 100, 0.8)}%` }} /></div>
          <div className="ev-val"><strong>{fmtPct(r.value)}</strong> <span className="muted">{r.note}</span></div>
        </div>
      ))}
      <p className="small muted">{t("Chance of such a concentration without a common cause:")} <strong>{e.chance_text}</strong> · {t("{x}× the usual rate.", { x: fmtNum(e.lift, 1) })}</p>
    </div>
  );
}

/** Incidents of the selected period (anomalies grouped by shared cause), shown on the Reports page. */
export function IncidentsPanel() {
  const { filters } = useFilters();
  const nav = useNavigate();
  const { data, error, reload } = useApi<IncidentList>(`/incidents${query({ start: filters.start, end: filters.end, category: filters.category })}`,
    { topics: ["scores"], start: filters.start, end: filters.end, category: filters.category });
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const grouped = data.items.filter((i) => i.grouped);
  const isolated = data.items.filter((i) => !i.grouped);
  const risk = data.items.reduce((s, i) => s + i.payments_at_risk, 0);
  const days = data.items.reduce((s, i) => s + i.n_merchant_days, 0);
  const open = (i: Incident) => nav(`/reports/incidents/${i.id}${query({ start: filters.start, end: filters.end })}`);
  return (
    <div>
      <div className="kpi-grid kpi-grid-4">
        <div className="kpi"><div className="kpi-label">{t("Incidents")}</div><div className="kpi-value">{data.items.length}</div>
          <div className="kpi-foot muted">{fmtPeriod(data.period.start, data.period.end)}</div></div>
        <div className="kpi"><div className="kpi-label">{t("Multi-merchant incidents")}</div><div className="kpi-value">{grouped.length}</div>
          <div className="kpi-foot muted">{t("{n} merchants involved", { n: grouped.reduce((s, i) => s + i.n_merchants, 0) })}</div></div>
        <div className="kpi"><div className="kpi-label">{t("Merchant-specific")}</div><div className="kpi-value">{isolated.length}</div>
          <div className="kpi-foot muted">{t("{n} anomalous merchant-days in total", { n: days })}</div></div>
        <div className="kpi"><div className="kpi-label">{t("Payments at risk")}</div><div className="kpi-value kpi-small">{fmtDzd(risk)}</div>
          <div className="kpi-foot muted">{t("missing or rejected vs usual")}</div></div>
      </div>

      <Card title={t("Multi-merchant incidents")}>
        {grouped.length === 0 ? <Empty text={t("No shared pattern in this period: every anomaly is specific to one merchant.")} /> : (
          <div className="incident-list">
            {grouped.map((i) => (
              <div key={i.id} className="incident" onClick={() => open(i)}>
                <div className="incident-head">
                  <Badge level={i.criticality} />
                  <strong>{i.title}</strong>
                  <span className="muted">{fmtPeriod(i.start, i.end)}</span>
                  <span className="tag">{t(KIND_LABEL[i.kind])}</span>
                </div>
                {i.evidence && <EvidenceBars e={i.evidence} />}
                <div className="incident-foot">
                  <span><span className="muted">{t("Owner")}</span> <strong>{i.owner}</strong></span>
                  <span><span className="muted">{t("At risk")}</span> <strong>{fmtDzd(i.payments_at_risk)}</strong></span>
                  <span className="muted small">{i.merchant_ids?.join(", ")}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title={t("Merchant-specific incidents")}>
        {isolated.length === 0 ? <Empty text={t("None in this period.")} /> : (
          <table className="table table-hover">
            <thead><tr><th>{t("Criticality")}</th><th>{t("Incident")}</th><th>{t("Period")}</th><th className="num">{t("Days")}</th>
              <th className="num">{t("Payments at risk")}</th><th>{t("Owner")}</th></tr></thead>
            <tbody>
              {isolated.map((i) => (
                <tr key={i.id} onClick={() => open(i)}>
                  <td><Badge level={i.criticality} /></td>
                  <td>{i.title}</td>
                  <td>{fmtPeriod(i.start, i.end)}</td>
                  <td className="num">{i.n_merchant_days}</td>
                  <td className="num">{i.payments_at_risk ? fmtDzd(i.payments_at_risk) : i.unusual_value ?
                    <span className="muted">{t("{v} unusual", { v: fmtDzd(i.unusual_value) })}</span> : "–"}</td>
                  <td className="muted">{i.owner}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

export function IncidentDetail() {
  const { id = "" } = useParams();
  const { filters } = useFilters();
  const { data, error, reload } = useApi<Incident>(`/incidents/${encodeURIComponent(id)}${query({ start: filters.start, end: filters.end })}`,
    { topics: ["scores"], start: filters.start, end: filters.end });
  const { generate, busy, error: genError } = useGenerateReport();
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const tl = data.timeline;
  return (
    <div>
      <div className="crumbs"><Link to="/reports">{t("Reports")}</Link> / {data.id}</div>
      <PageHeader title={<>{data.title} <Badge level={data.criticality} /></>}
        subtitle={`${fmtPeriod(data.start, data.end)} · ${t(KIND_LABEL[data.kind])} · ${t("{m} merchant(s), {d} merchant-day(s)", { m: data.n_merchants, d: data.n_merchant_days })}`}
        actions={<button className="btn btn-primary" disabled={busy}
          onClick={() => generate({ kind: "incident", incident_id: data.id, start: filters.start || undefined, end: filters.end || undefined })}>
          {busy ? t("Generating…") : t("Generate incident report")}</button>} />
      {genError && <div className="form-error">{genError}</div>}
      <div className="grid-2">
        <Card title={t("What to do")}>
          <p><span className="muted">{t("Owner")}</span><br /><strong>{data.owner}</strong></p>
          <p><span className="muted">{t("First step")}</span><br />{data.first_step}</p>
          <p><span className="muted">{t("Impact")}</span><br />
            {data.payments_at_risk > 0 && <><strong>{fmtDzd(data.payments_at_risk)}</strong> {t("payments at risk")}<br /></>}
            {data.unusual_value > 0 && <><strong>{fmtDzd(data.unusual_value)}</strong> {t("unusual value to confirm")}</>}
            {!data.payments_at_risk && !data.unusual_value && "–"}</p>
        </Card>
        <Card title={data.grouped ? t("Why these merchants are one incident") : t("Why it is merchant-specific")}>
          {data.evidence ? <EvidenceBars e={data.evidence} /> :
            <p>{t("No other merchant showed the same problem at the same time, so the cause is specific to this merchant.")}</p>}
          {tl && (
            <table className="table">
              <thead><tr><th>{t("{ch}, all merchants", { ch: tl.channel })}</th><th className="num">{t("Payments")}</th><th className="num">{t("Rejected")}</th></tr></thead>
              <tbody>
                <tr><td className="muted">{t("Usual (previous 28 days)")}</td><td className="num">{t("{n} / day", { n: fmtInt(Math.round(tl.usual.payments_per_day)) })}</td>
                  <td className="num">{fmtPct(tl.usual.rejection_rate)}</td></tr>
                {tl.days.map((d) => <tr key={d.date} className="row-primary"><td>{fmtDate(d.date)}</td>
                  <td className="num">{fmtInt(d.payments)}</td><td className="num"><strong>{fmtPct(d.rejection_rate)}</strong></td></tr>)}
              </tbody>
            </table>
          )}
        </Card>
      </div>
      <Card title={t("Merchants affected ({n})", { n: data.merchants?.length ?? 0 })}>
        <table className="table">
          <thead><tr><th>{t("Merchant")}</th><th>{t("Category")}</th><th>{t("Days")}</th><th>{t("Anomaly")}</th><th>{t("Criticality")}</th><th className="num">{t("At risk")}</th></tr></thead>
          <tbody>
            {data.merchants?.map((m) => (
              <tr key={m.merchant_id}>
                <td><Link to={`/merchants/${m.merchant_id}`}><strong>{m.merchant_id}</strong></Link></td>
                <td className="muted">{m.category}</td>
                <td>{m.dates.map(fmtDate).join(", ")}</td>
                <td>{m.anomaly_types.join(", ")}</td>
                <td><Badge level={m.criticality} /></td>
                <td className="num">{m.payments_at_risk ? fmtDzd(m.payments_at_risk) : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {data.near_misses && data.near_misses.length > 0 && (
        <Card title={t("Near-misses ({n})", { n: data.near_misses.length })}>
          <p className="small muted">{t("Same pattern on the same day, below the alert threshold. These merchants were probably affected too; include them when checking the cause.")}</p>
          <table className="table">
            <thead><tr><th>{t("Merchant")}</th><th>{t("Category")}</th><th>{t("Date")}</th><th>{t("How unusual for this merchant")}</th></tr></thead>
            <tbody>
              {data.near_misses.map((n) => (
                <tr key={`${n.merchant_id}${n.date}`}>
                  <td><Link to={`/merchants/${n.merchant_id}`}>{n.merchant_id}</Link></td>
                  <td className="muted">{n.category}</td><td>{fmtDate(n.date)}</td><td>{n.chance_text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
