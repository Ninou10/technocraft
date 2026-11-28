// Next best action for a queue item (contract frozen with the backend, GET /api/recommendations[/{item_id}]).
// Texts (action, reasons, message, ...) arrive already translated (Accept-Language); only labels are translated here.
// Every component hides itself while the backend has no recommendation for the item, so a page never breaks.
import { useState } from "react";
import { Link } from "react-router-dom";
import { query } from "../api";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Rec, RecStatus } from "../types";
import { Badge } from "./ui";

const STATUS_LABEL: Record<RecStatus, string> = {
  OPEN: "Open", RECOVERING: "Recovering", RESOLVED: "Resolved", STILL_FAILING: "Still failing",
};
const CONTACT_LABEL: Record<string, string> = {
  phone: "Phone call", email: "Email", daily_list: "Daily list", digest: "Weekly digest",
};

/** Status chip: OPEN / RECOVERING / RESOLVED / STILL FAILING. */
export function RecStatusChip({ status }: { status: RecStatus }) {
  return <span className={`rec-status rec-${status.toLowerCase()}`}>{t(STATUS_LABEL[status] ?? status)}</span>;
}

/** One line for a queue row: status, level, owner, deadline. */
export function RecSummary({ rec }: { rec: Rec }) {
  return (
    <span className="rec-summary">
      <RecStatusChip status={rec.status} /> <Badge level={rec.level} />
      <span className="muted"> {rec.owner_label}{rec.deadline_label ? ` · ${rec.deadline_label}` : ""}</span>
    </span>
  );
}

function minutes(m: number | null): string {
  if (m === null || m === undefined) return "–";
  return m < 60 ? t("{n} min", { n: m }) : t("{n} h", { n: Math.round(m / 6) / 10 });
}

/** Full card for one item (network incident, merchant episode, rule anomaly, LIFE-… life cycle item). */
export function RecommendationCard({ itemId }: { itemId: string | null | undefined }) {
  const { data: r, error } = useApi<Rec>(itemId ? `/recommendations/${encodeURIComponent(itemId)}` : null,
    { topics: ["scores"] });
  const [copied, setCopied] = useState(false);
  if (!itemId || error || !r) return null;
  const copy = () => navigator.clipboard?.writeText(r.message).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
  return (
    <section className={`card rec-card rec-level-${r.level.toLowerCase()}`}>
      <header className="card-head">
        <h2>{t("What to do")} <span className="muted small">{r.action_id}</span></h2>
        <div className="card-actions"><RecStatusChip status={r.status} /> <Badge level={r.level} /></div>
      </header>
      {r.verify_first && <p className="note">{t("Verify first: this alert rests on moderate evidence.")}</p>}
      <p className="rec-action"><strong>{r.action}</strong></p>
      <dl className="rec-facts">
        <div><dt>{t("Owner")}</dt><dd>{r.owner_label}</dd></div>
        <div><dt>{t("Contact")}</dt><dd>{t(CONTACT_LABEL[r.contact] ?? r.contact)}</dd></div>
        <div><dt>{t("Acknowledge within")}</dt><dd>{minutes(r.ack_minutes)}</dd></div>
        <div><dt>{t("Act within")}</dt><dd>{r.deadline_label || minutes(r.act_minutes)}</dd></div>
        {r.dzd_per_hour > 0 && <div><dt>{t("Payments at risk per hour")}</dt>
          <dd>{t("{v} DZD", { v: Math.round(r.dzd_per_hour).toLocaleString() })}</dd></div>}
      </dl>
      {r.reasons.length > 0 && (<>
        <h3>{t("Why")}</h3>
        <ul className="factors">{r.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
      </>)}
      {r.escalation && <p className="small"><span className="muted">{t("If nothing changes:")} </span>{r.escalation}</p>}
      <p className="small"><span className="muted">{t("Resolved when:")} </span>{r.resolved_when}</p>
      {r.status !== "OPEN" && (
        <p className="small muted">{t("Normal days since the alert: {n}", { n: r.normal_days_after })}</p>
      )}
      {r.similar && r.similar.n > 0 && (
        <p className="small muted">{t("{n} similar past cases, which lasted {d} days (median)", { n: r.similar.n, d: r.similar.median_days })}</p>
      )}
      {r.message && (<>
        <h3>{t("Message to send")}</h3>
        <pre className="rec-message">{r.message}</pre>
        <button type="button" className="btn" onClick={copy}>{copied ? t("Copied") : t("Copy message")}</button>
      </>)}
    </section>
  );
}

/** Every open recommendation for one merchant (queue items + its LIFE-… item), for the merchant page. */
export function MerchantRecommendations({ merchantId }: { merchantId: string }) {
  const { data, error } = useApi<{ items: Rec[] }>(`/recommendations${query({ merchant_id: merchantId })}`,
    { topics: ["scores"], merchant: merchantId });
  if (error || !data || data.items.length === 0) return null;
  return (
    <section className="card">
      <header className="card-head"><h2>{t("Recommended actions")}</h2></header>
      <table className="table">
        <thead><tr><th>{t("Status")}</th><th>{t("Action")}</th><th>{t("Owner")}</th><th>{t("Deadline")}</th></tr></thead>
        <tbody>
          {data.items.map((r) => (
            <tr key={r.item_id}>
              <td><RecStatusChip status={r.status} /> <Badge level={r.level} /></td>
              <td>{r.item_id.startsWith("MER-") && r.item_id.includes("-E")
                ? <Link to={`/anomalies/${r.item_id}`}>{r.action}</Link> : r.action}</td>
              <td>{r.owner_label}</td>
              <td>{r.deadline_label || "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
