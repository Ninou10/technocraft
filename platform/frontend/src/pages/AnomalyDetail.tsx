import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { query } from "../api";
import { MerchantActivity } from "../components/charts";
import { RecommendationCard } from "../components/Recommendation";
import { Badge, Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { fmtDate, fmtDzd, fmtIndicator, fmtNum, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { AnomalyDetail as Detail } from "../types";

const MODEL_LABELS: [keyof Detail["model"], string][] = [
  ["statistical", "Statistical engine"], ["logistic", "Logistic regression"], ["autoencoder", "Autoencoder"],
];

// why the priority score has its value (ai_engine/models/priority.py); translated with t()
const PRIORITY_REASON: Record<string, string> = {
  channel_outage: "always critical: one channel failing at several merchants",
  contactless_cap: "always critical: accepted contactless (NFC) payment above 2,500 DZD",
  food_limit: "food payment above 25,000 DZD",
  network_member: "part of a network incident (the incident is always critical)",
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
  const { data: d, error, reload } = useApi<Detail>(id ? `/anomalies/${encodeURIComponent(id)}` : null,
    { topics: ["scores"], merchant: id?.replace(/-E\d+$/, "") });
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!d) return <Loading />;

  const txLink = `/transactions${query({ merchant_id: d.merchant_id, start: d.start_date, end: d.end_date })}`;
  return (
    <div>
      <div className="crumbs"><Link to="/anomalies">{t("Anomalies")}</Link> / {d.id}</div>
      <PageHeader
        title={<>{d.type_label} <Badge level={d.criticality} /></>}
        subtitle={<>
          <Link to={`/merchants/${d.merchant_id}`}><strong>{d.merchant_id}</strong></Link> · {t(d.category)} ·{" "}
          {fmtPeriod(d.start_date, d.end_date)} ({t(d.n_days > 1 ? "{n} days" : "{n} day", { n: d.n_days })})
          {d.impact_dzd > 0 && <> · {t("{v} of payments at risk", { v: fmtDzd(d.impact_dzd) })}</>}
        </>}
        actions={<>
          <button className="btn" onClick={() => nav(`/merchants/${d.merchant_id}`)}>{t("Merchant view")}</button>
          <button className="btn" onClick={() => nav(txLink)}>{t("Transactions")}</button>
        </>}
      />

      {d.severity !== undefined && (
        <section className="card prio-strip">
          <div className="prio-strip-score">
            <span className="muted small">{t("Priority")}</span>
            <strong>{d.severity} / 100</strong> <Badge level={d.criticality} />
            {!!d.adjustment && <span className={`adj ${d.adjustment > 0 ? "up" : "down"}`}>
              {" "}{t("({b} before feedback, {a})", { b: d.severity_base ?? "", a: `${d.adjustment > 0 ? "+" : ""}${d.adjustment}` })}</span>}
          </div>
          <PriorityFeedback id={d.id} adjustable={d.adjustable !== false} n={d.feedback_n ?? 0} onDone={reload} />
        </section>
      )}

      <div className="grid-2-1">
        <Card title={t("What happened")}>
          <p className="explanation">{d.explanation}</p>
          {d.network_merchants >= 3 && (
            <p className="note">{t("This is a network incident: {ch} failed at {n} merchants on the same day.",
              { ch: d.network_channel ? t(d.network_channel) : t("one channel"), n: d.network_merchants })}</p>
          )}
          <h3>{t("Observed vs usual (peak day {d})", { d: fmtDate(d.peak_date) })}</h3>
          <table className="table">
            <thead><tr><th>{t("Indicator")}</th><th className="num">{t("Observed")}</th><th className="num">{t("Usual")}</th></tr></thead>
            <tbody>
              {d.indicators.map((i) => (
                <tr key={i.key} className={i.primary ? "row-primary" : ""}>
                  <td>{i.label}{i.primary && <span className="tag">{t("behind this alert")}</span>}</td>
                  <td className="num">{fmtIndicator(i.observed, i.unit)}</td>
                  <td className="num">{fmtIndicator(i.reference, i.unit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            {t("\"Usual\" = this merchant's own previous 28 days, adjusted for the day of the week")}
            {d.model.reference !== "own_history" && t(" (blended with similar merchants: short history)")}.
          </p>
        </Card>

        <Card title={t("Why it was flagged")}>
          {d.severity !== undefined && (<>
            <h3>{t("Priority")}</h3>
            <p className="small"><strong>{d.severity} / 100</strong>
              {!!d.adjustment && <span className={`adj ${d.adjustment > 0 ? "up" : "down"}`}>
                {" "}{t("({b} before feedback, {a})", { b: d.severity_base ?? "", a: `${d.adjustment > 0 ? "+" : ""}${d.adjustment}` })}</span>}
              {PRIORITY_REASON[d.priority_reason ?? ""] && <> · {t(PRIORITY_REASON[d.priority_reason ?? ""])}</>}</p>
            {(d.priority_drivers ?? []).length > 0 && (
              <p className="small"><span className="muted">{t("Main factors:")} </span>
                {(d.priority_drivers ?? []).map((p) => t(PRIORITY_DRIVER[p] ?? p)).join(", ")}</p>)}
          </>)}
          {(d.checks ?? []).length > 0 && (<>
            <h3>{t("Checked before alerting")}</h3>
            <ul className="factors">{(d.checks ?? []).map((c) => <li key={c}>{c}</li>)}</ul>
          </>)}
          <h3>{t("Contributing factors")}</h3>
          <ul className="factors">{d.contributing_factors.map((f) => <li key={f}>{f}</li>)}</ul>
          <details className="tech-details">
            <summary>{t("Technical details (models)")}</summary>
          <h3>{t("Model evidence")}</h3>
            {MODEL_LABELS.map(([k, label]) => {
              const v = d.model[k] as number;
              return (
                <div key={k} className="evidence">
                  <span>{t(label)}</span>
                  <div className="bar"><div className="bar-fill" style={{ width: `${v * 100}%` }} /></div>
                  <span className="num">{t("{n}th pct.", { n: Math.round(v * 100) })}</span>
                </div>
              );
            })}
            <p className="muted small">{t("How unusual the peak day is for each model, compared with all training days.")}</p>
            {d.model.unusual_features.length > 0 && (
              <p className="small"><span className="muted">{t("Most unusual indicators:")} </span><span className="mono">{d.model.unusual_features.join(", ")}</span></p>
            )}
          </details>
        </Card>
      </div>

      <Card title={t("{m} activity around the anomaly", { m: d.merchant_id })}>
        <MerchantActivity data={d.context} highlight={{ start: d.start_date, end: d.end_date }} />
        <div className="legend">
          <span><i className="sw sw-accent" />{t("Transactions")}</span>
          <span><i className="sw sw-dash" />{t("Usual level")}</span>
          <span><i className="sw sw-alert" />{t("Anomalous day")}</span>
        </div>
      </Card>

      {d.days.length > 1 && (
        <Card title={t("Day by day")}>
          <table className="table">
            <thead><tr><th>{t("Date")}</th><th>{t("Signal")}</th><th>{t("Explanation")}</th><th className="num">{t("Score")}</th></tr></thead>
            <tbody>
              {d.days.map((x) => (
                <tr key={x.date}><td>{fmtDate(x.date)}</td><td>{x.type_label}</td><td className="small">{x.explanation}</td>
                  <td className="num">{x.severity ?? fmtNum(x.score)}{x.criticality && <> <Badge level={x.criticality} /></>}</td></tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {/* last, once the problem is understood: what to do and who handles it (a network member shows its incident's
          recommendation: one ticket, not 29) */}
      <RecommendationCard itemId={d.incident_id || d.id} />
    </div>
  );
}

/** Is this priority right? The answer re-adjusts the scoring weights of this anomaly type (backend app/feedback.py). */
function PriorityFeedback({ id, adjustable, n, onDone }: { id: string; adjustable: boolean; n: number; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState("");
  const [err, setErr] = useState("");
  if (!adjustable) return <p className="small muted">{t("Set by a rule: this priority is fixed, not adjusted by feedback.")}</p>;
  const send = async (verdict: "less" | "right" | "more") => {
    setBusy(true);
    setErr("");
    try {
      await api(`/anomalies/${encodeURIComponent(id)}/feedback`, { method: "POST", body: JSON.stringify({ verdict }) });
      setSent(verdict);
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : t("Request failed"));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="prio-feedback">
      <span className="small">{t("Is this priority right?")}</span>
      <div className="prio-feedback-buttons">
        <button type="button" className="btn btn-outline" disabled={busy} onClick={() => send("less")}>▼ {t("Worth less")}</button>
        <button type="button" className="btn btn-outline" disabled={busy} onClick={() => send("right")}>✓ {t("About right")}</button>
        <button type="button" className="btn btn-outline" disabled={busy} onClick={() => send("more")}>▲ {t("Worth more")}</button>
      </div>
      <span className="small muted">{sent ? t("Thanks: the scoring of this anomaly type was re-adjusted.") : ""}
        {" "}{t("{n} answer(s) so far for this anomaly type.", { n })}</span>
      {err && <span className="small bad">{err}</span>}
    </div>
  );
}
