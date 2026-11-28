// Next best action for a queue item (contract frozen with the backend, GET /api/recommendations[/{item_id}]).
// Texts (action, reasons, message, ...) arrive already translated (Accept-Language); only labels are translated here.
// Every component hides itself while the backend has no recommendation for the item, so a page never breaks.
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, query } from "../api";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { OperatorAction, OperatorState, Rec, RecStatus } from "../types";
import { Badge } from "./ui";

const STATUS_LABEL: Record<RecStatus, string> = {
  OPEN: "Open", RECOVERING: "Recovering", RESOLVED: "Resolved", STILL_FAILING: "Still failing",
};
const CONTACT_LABEL: Record<string, string> = {
  phone: "Phone call", email: "Email", daily_list: "Daily list", digest: "Weekly digest",
};

const OPERATOR_LABEL: Record<OperatorState, string> = {
  NEW: "Not handled yet", ACKNOWLEDGED: "Acknowledged", DONE: "Done", NOT_USEFUL: "Not relevant",
};
const ACTION_LABEL: Record<OperatorAction, string> = {
  ack: "Acknowledge", done: "Mark as done", not_useful: "Not relevant", reopen: "Reopen",
};
// which buttons each operator state offers
const NEXT: Record<OperatorState, OperatorAction[]> = {
  NEW: ["ack", "done", "not_useful"], ACKNOWLEDGED: ["done", "not_useful"], DONE: ["reopen"], NOT_USEFUL: ["reopen"],
};

/** Operator state chip (who handles it), separate from the data status (did activity come back). */
export function OperatorChip({ state }: { state?: OperatorState }) {
  if (!state) return null;
  return <span className={`rec-status rec-op-${state.toLowerCase()}`}>{t(OPERATOR_LABEL[state] ?? state)}</span>;
}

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
  const { data: fetched, error } = useApi<Rec>(itemId ? `/recommendations/${encodeURIComponent(itemId)}` : null,
    { topics: ["scores"] });
  const [copied, setCopied] = useState(false);
  const [updated, setUpdated] = useState<Rec | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [actError, setActError] = useState<string | null>(null);
  const r = updated && updated.item_id === fetched?.item_id ? updated : fetched;
  if (!itemId || error || !r) return null;
  const act = async (action: OperatorAction) => {
    if (action === "not_useful" && !note.trim()) {   // the only label we get for later learning: say why
      setActError(t("Say why it is not relevant (note required)."));
      return;
    }
    setBusy(true);
    setActError(null);
    try {
      const body = JSON.stringify(note.trim() ? { state: action, note: note.trim().slice(0, 500) } : { state: action });
      setUpdated(await api<Rec>(`/recommendations/${encodeURIComponent(r.item_id)}/state`, { method: "POST", body }));
      setNote("");
    } catch (e) {
      setActError(e instanceof Error ? e.message : t("Request failed"));
    } finally {
      setBusy(false);
    }
  };
  const copy = () => navigator.clipboard?.writeText(r.message).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
  return (
    <section className={`card rec-card rec-level-${r.level.toLowerCase()}`}>
      <header className="card-head">
        <h2>{t("What to do")} <span className="muted small">{r.action_id}</span></h2>
        <div className="card-actions"><OperatorChip state={r.operator_state} /> <RecStatusChip status={r.status} /> <Badge level={r.level} /></div>
      </header>
      {r.escalate?.needed && <p className="note"><strong>{t("Escalate:")} </strong>{r.escalate.reason}</p>}
      {r.verify_first && <p className="note">{t("Verify first: check the day's transactions before contacting anyone (reason below).")}</p>}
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
      {r.diagnosis && <SuggestedCause d={r.diagnosis} />}
      {r.escalation && <p className="small"><span className="muted">{t("If nothing changes:")} </span>{r.escalation}</p>}
      <p className="small"><span className="muted">{t("Resolved when:")} </span>{r.resolved_when}</p>
      {r.status !== "OPEN" && (
        <p className="small muted">{t("Normal days since the alert: {n}", { n: r.normal_days_after })}</p>
      )}
      {r.similar && r.similar.n > 0 && (
        <p className="small muted">{t("{n} similar past cases, which lasted {d} days (median)", { n: r.similar.n, d: r.similar.median_days })}</p>
      )}
      {r.operator_state && (
        <div className="rec-operator">
          <h3>{t("Handling")}</h3>
          {r.operator && <p className="small muted">{t("{s} by {u} on {d}", {
            s: t(OPERATOR_LABEL[r.operator_state] ?? r.operator_state), u: r.operator, d: (r.operator_at ?? "").replace("T", " ").slice(0, 16),
          })}{r.operator_note ? ` · ${r.operator_note}` : ""}</p>}
          <div className="toolbar">
            <input aria-label={t("Note (optional)")} placeholder={t("Note (required for Not relevant: not a real problem / wrong team / already known)")} value={note} maxLength={500}
              onChange={(e) => setNote(e.target.value)} />
            {NEXT[r.operator_state].map((a, k) => (
              <button key={a} type="button" className={`btn ${k === 0 ? "btn-primary" : "btn-outline"}`} disabled={busy} onClick={() => act(a)}>
                {t(ACTION_LABEL[a])}
              </button>
            ))}
          </div>
          {actError && <p className="small bad">{actError}</p>}
          <p className="small muted">{t("Marking as done does not close the alert: it is resolved only when the data shows normal activity again.")}</p>
          {(r.history ?? []).length > 0 && (
            <details className="small"><summary>{t("History ({n})", { n: (r.history ?? []).length })}</summary>
              <ul>{(r.history ?? []).map((h, k) => (
                <li key={k}>{(h.at ?? "").replace("T", " ").slice(0, 16)} · {h.user} · {t(OPERATOR_LABEL[h.state as OperatorState] ?? h.state)}{h.note ? ` · ${h.note}` : ""}</li>
              ))}</ul>
            </details>
          )}
        </div>
      )}
      {r.message && (<>
        <h3>{t("Message to send")}</h3>
        <pre className="rec-message">{r.message}</pre>
        <button type="button" className="btn" onClick={copy}>{copied ? t("Copied") : t("Copy message")}</button>
      </>)}
    </section>
  );
}

/** The learned diagnosis (Stitch design: "Suggested cause"): neutral confidence bar, evidence, other possibilities.
 *  Worded as a suggestion, never as a finding: it is learned from past cases, mostly injected ones. */
function SuggestedCause({ d }: { d: NonNullable<Rec["diagnosis"]> }) {
  const pct = Math.round(d.confidence * 100);
  return (
    <div className="cause">
      <div className="cause-head">
        <span className="section-label">{t("Suggested cause")}</span>
        {d.learned_from && <span className="muted small">{d.learned_from}</span>}
      </div>
      {d.uncertain && <p className="note note-soft">{d.uncertain_label || t("Uncertain: check before acting.")}</p>}
      <div className="cause-main"><strong>{d.cause_label}</strong><span className="cause-pct">{pct}%</span></div>
      <div className="cause-bar"><div style={{ width: `${pct}%` }} /></div>
      {d.evidence.length > 0 && <ul className="factors">{d.evidence.map((e) => <li key={e}>{e}</li>)}</ul>}
      {d.suggested_action && (
        <p className="small"><span className="muted">{t("Suggested for this cause:")} </span>{d.suggested_action}
          {d.suggested_owner_label && <span className="muted"> · {d.suggested_owner_label}</span>}</p>
      )}
      {d.alternatives.length > 0 && (
        <div className="cause-alt"><span className="section-label">{t("Other possibilities")}</span>
          {d.alternatives.map((a) => <span key={a.cause} className="chip">{a.cause_label} <span className="muted">{Math.round(a.confidence * 100)}%</span></span>)}
        </div>
      )}
    </div>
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
