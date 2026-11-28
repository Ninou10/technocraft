import { Link, useNavigate, useParams } from "react-router-dom";
import { query } from "../api";
import { MerchantActivity } from "../components/charts";
import { Badge, Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { fmtDate, fmtDzd, fmtIndicator, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { AnomalyDetail as Detail } from "../types";

const MODEL_LABELS: [keyof Detail["model"], string][] = [
  ["statistical", "Statistical engine"], ["logistic", "Logistic regression"], ["autoencoder", "Autoencoder"],
];

// why the priority score has its value (ai_engine/models/priority.py)
const PRIORITY_REASON: Record<string, string> = {
  channel_outage: "always critical: one channel failing at several merchants",
  contactless_cap: "always critical: accepted contactless (NFC) payment above 2,500 DZD",
  floor: "minimum for a detected anomaly",
};
const PRIORITY_DRIVER: Record<string, string> = {
  p_strength: "how unusual the day is", p_size: "size of the problem", p_money: "money involved",
  p_duration: "duration", p_recurrence: "came back recently", p_merchant_size: "merchant size",
  p_spread: "merchants affected",
};

export default function AnomalyDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const { data: d, error, reload } = useApi<Detail>(id ? `/anomalies/${encodeURIComponent(id)}` : null);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!d) return <Loading />;

  const txLink = `/transactions${query({ merchant_id: d.merchant_id, start: d.start_date, end: d.end_date })}`;
  return (
    <div>
      <div className="crumbs"><Link to="/anomalies">Anomalies</Link> / {d.id}</div>
      <PageHeader
        title={<>{d.type_label} <Badge level={d.criticality} />{d.catalog_id && <span className="tag">{d.catalog_id} {d.catalog_type}</span>}</>}
        subtitle={<>
          <Link to={`/merchants/${d.merchant_id}`}><strong>{d.merchant_id}</strong></Link> · {d.category} ·{" "}
          {fmtPeriod(d.start_date, d.end_date)} ({d.n_days} day{d.n_days > 1 ? "s" : ""}) · priority {d.severity}/100 (rank {d.priority_rank})
          {d.subtype && <> · {d.subtype.replace(/_/g, " ").toLowerCase()}</>}
          {d.recurrence && d.recurrence !== "ISOLATED" && <> · {d.recurrence.replace(/_/g, " ").toLowerCase()}</>}
          {d.impact_dzd > 0 && <> · {fmtDzd(d.impact_dzd)} of payments at risk</>}
          {PRIORITY_REASON[d.priority_reason] && <> · {PRIORITY_REASON[d.priority_reason]}</>}
          {d.priority_drivers.length > 0 && <> · main factors: {d.priority_drivers.map((p) => PRIORITY_DRIVER[p] ?? p).join(", ")}</>}
          {d.incident_id.startsWith("INC-") && <> · <Link to="/incidents">part of incident {d.incident_id}</Link></>}
        </>}
        actions={<>
          <button className="btn" onClick={() => nav(`/merchants/${d.merchant_id}`)}>Merchant view</button>
          <button className="btn" onClick={() => nav(txLink)}>Transactions</button>
        </>}
      />

      <div className="grid-2-1">
        <Card title="What happened">
          <p className="explanation">{d.explanation}</p>
          {d.network_merchants >= 3 && (
            <p className="note">This is a network incident: {d.network_channel || "one channel"} failed at {d.network_merchants} merchants on the same day.</p>
          )}
          <h3>Observed vs usual (peak day {fmtDate(d.peak_date)})</h3>
          <table className="table">
            <thead><tr><th>Indicator</th><th className="num">Observed</th><th className="num">Usual</th></tr></thead>
            <tbody>
              {d.indicators.map((i) => (
                <tr key={i.key} className={i.primary ? "row-primary" : ""}>
                  <td>{i.label}{i.primary && <span className="tag">behind this alert</span>}</td>
                  <td className="num">{fmtIndicator(i.observed, i.unit)}</td>
                  <td className="num">{fmtIndicator(i.reference, i.unit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            "Usual" = this merchant's own previous 28 days, adjusted for the day of the week
            {d.model.reference !== "own_history" && " (blended with similar merchants: short history)"}.
          </p>
        </Card>

        <Card title="Why it was flagged">
          <h3>Contributing factors</h3>
          <ul className="factors">{d.contributing_factors.map((f) => <li key={f}>{f}</li>)}</ul>
          {d.checks.length > 0 && (<>
            <h3>Checked before alerting</h3>
            <ul className="factors">{d.checks.map((c) => <li key={c}>{c}</li>)}</ul>
          </>)}
          <h3>Model evidence</h3>
          {MODEL_LABELS.map(([k, label]) => {
            const v = d.model[k] as number;
            return (
              <div key={k} className="evidence">
                <span>{label}</span>
                <div className="bar"><div className="bar-fill" style={{ width: `${v * 100}%` }} /></div>
                <span className="num">{Math.round(v * 100)}th pct.</span>
              </div>
            );
          })}
          <p className="muted small">How unusual the peak day is for each model, compared with all training days.</p>
          {d.model.unusual_features.length > 0 && (
            <p className="small"><span className="muted">Most unusual indicators: </span>{d.model.unusual_features.join(", ")}</p>
          )}
        </Card>
      </div>

      <Card title={`${d.merchant_id} activity around the anomaly`}>
        <MerchantActivity data={d.context} highlight={{ start: d.start_date, end: d.end_date }} />
        <div className="legend">
          <span><i className="sw sw-accent" />Transactions</span>
          <span><i className="sw sw-dash" />Usual level</span>
          <span><i className="sw sw-alert" />Anomalous day</span>
        </div>
      </Card>

      {d.days.length > 1 && (
        <Card title="Day by day">
          <table className="table">
            <thead><tr><th>Date</th><th>Signal</th><th>Explanation</th><th className="num">Priority</th></tr></thead>
            <tbody>
              {d.days.map((x) => (
                <tr key={x.date}><td>{fmtDate(x.date)}</td><td>{x.type_label}</td><td className="small">{x.explanation}</td>
                  <td className="num">{x.severity} <Badge level={x.criticality} /></td></tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
