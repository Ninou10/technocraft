// "What first": the priority queue. Every anomaly of every type in one order (score 0-100, then merchants affected,
// then payments at risk, then the most recent), each row with its next best action (components/Recommendation.tsx).
import { useState } from "react";
import { Link } from "react-router-dom";
import { query } from "../api";
import { RecommendationCard, RecStatusChip, RecSummary } from "../components/Recommendation";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate, fmtDzd, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { Scope } from "../live";
import { t } from "../i18n";
import { Page, QueueItem, QueueItemDetail, Rec } from "../types";

export default function Queue() {
  const { filters } = useFilters();
  const [open, setOpen] = useState<string | null>(null);
  const scope: Scope = { topics: ["scores"], start: filters.start, end: filters.end };
  // the whole queue (it can exceed one 200-row page): page 1, then page 2 when there is one
  const { data, error, reload } = useApi<Page<QueueItem>>(`/queue${query({ start: filters.start, end: filters.end, page_size: 200 })}`, scope);
  const more = data && data.total > 200;
  const { data: data2 } = useApi<Page<QueueItem>>(more ? `/queue${query({ start: filters.start, end: filters.end, page_size: 200, page: 2 })}` : null, scope);
  const [showRules, setShowRules] = useState(true);
  const { data: recs } = useApi<{ items: Rec[] }>(`/recommendations${query({ start: filters.start, end: filters.end })}`, scope);
  const byItem = new Map<string, Rec>();
  for (const r of recs?.items ?? []) for (const id of [r.item_id, ...(r.covers ?? [])]) byItem.set(id, r);
  // not anomalies, so no rank in the queue: network decisions (NET-...) and the life cycle watch list (LIFE-...)
  const decisions = (recs?.items ?? []).filter((r) => r.item_id.startsWith("NET-"));
  const LEVEL_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
  const watch = (recs?.items ?? []).filter((r) => r.item_id.startsWith("LIFE-"))
    .sort((a, b) => LEVEL_ORDER.indexOf(a.level) - LEVEL_ORDER.indexOf(b.level));
  // merchant cards waiting for a network decision: NET-CONTACTLESS <- RULE-CONTACTLESS-MER-...
  const waiting = (net: Rec) => (recs?.items ?? []).filter((r) => r.item_id.startsWith(net.item_id.replace(/^NET-/, "RULE-") + "-")).length;

  return (
    <div>
      <PageHeader title={t("What first: priority queue")}
        subtitle={t("Every anomaly of every type in one order: priority score (0-100), then merchants affected, then payments at risk, then the most recent.")} />
      {decisions.length > 0 && (
        <Card title={t("Decisions for SATIM")} className="rec-strip rec-decisions">
          <p className="muted small">{t("Network-level decisions, not anomalies: they have no rank in the queue below.")}</p>
          {decisions.map((r) => (
            <div key={r.item_id}>
              {waiting(r) > 0 && <p className="small"><strong>{t("{n} merchant checks wait for this decision", { n: waiting(r) })}</strong></p>}
              <RecommendationCard itemId={r.item_id} />
            </div>
          ))}
        </Card>
      )}
      {watch.length > 0 && (
        <Card title={t("Watch list")} className="rec-strip">
          <table className="table">
            <thead><tr><th>{t("Status")}</th><th>{t("Merchant")}</th><th>{t("Action")}</th><th>{t("Owner")}</th></tr></thead>
            <tbody>
              {watch.map((r) => (
                <tr key={r.item_id}>
                  <td><RecStatusChip status={r.status} /> <Badge level={r.level} /></td>
                  <td><Link to={`/merchants/${r.item_id.replace(/^LIFE-/, "")}`}><strong>{r.item_id.replace(/^LIFE-/, "")}</strong></Link></td>
                  <td>{r.action}</td>
                  <td>{r.owner_label}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (() => {
        // same queue, same ranks, shown in two tables: the engine's anomalies first, then the rule anomalies
        const all = [...data.items, ...(data2?.items ?? [])];
        const detected = all.filter((i) => !i.rule);
        const rules = all.filter((i) => i.rule);
        return (<>
          <Card title={t("Anomalies to handle, in order ({n})", { n: detected.length })}>
            <QueueTable items={detected} byItem={byItem} open={open} setOpen={setOpen} />
            {detected.length === 0 && <Empty text={t("No anomaly in this period.")} />}
          </Card>
          {rules.length > 0 && (
            <Card title={t("Rule anomalies: contactless cap, food limit ({n})", { n: rules.length })}
              actions={<button type="button" className="btn btn-link" onClick={() => setShowRules(!showRules)}>{showRules ? t("Hide") : t("Show")}</button>}>
              <p className="muted small">{t("Same queue and same ranks as above; policy checks on single payments, never part of the anomaly predictions file.")}</p>
              {showRules && <QueueTable items={rules} byItem={byItem} open={open} setOpen={setOpen} />}
            </Card>
          )}
        </>);
      })()}
      {open && <QueuePanel id={open} rec={byItem.get(open)} />}
    </div>
  );
}

function QueueTable({ items, byItem, open, setOpen }: {
  items: QueueItem[]; byItem: Map<string, Rec>; open: string | null; setOpen: (id: string | null) => void;
}) {
  return (
            <table className="table table-hover">
              <thead>
                <tr><th className="num">#</th><th>{t("Level")}</th><th>{t("Anomaly")}</th><th>{t("Period")}</th>
                  <th className="num">{t("Merchants")}</th><th className="num">{t("Priority")}</th>
                  <th className="num">{t("Payments at risk")}</th><th>{t("Next action")}</th></tr>
              </thead>
              <tbody>
                {items.map((i) => {
                  const r = byItem.get(i.id);
                  return (
                    <tr key={i.id} onClick={() => setOpen(open === i.id ? null : i.id)} className={open === i.id ? "row-primary" : ""}>
                      <td className="num">{i.rank}</td>
                      <td><Badge level={i.criticality} /></td>
                      <td>
                        {i.catalog_id && <span className="muted">{i.catalog_id} · </span>}<strong>{i.type_label}</strong>
                        <span className="muted"> · {i.shared ? t("{n} merchants, one shared cause", { n: i.merchants }) : i.merchant_ids[0]}</span>
                        {i.rule && <span className="tag">{t("rule")}</span>}
                      </td>
                      <td>{fmtPeriod(i.start_date, i.end_date)}</td>
                      <td className="num">{i.merchants}</td>
                      <td className="num">{i.severity}</td>
                      <td className="num">{i.impact_dzd > 0 ? fmtDzd(i.impact_dzd) : "–"}</td>
                      <td>{r ? <RecSummary rec={r} /> : <span className="muted">–</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
  );
}

function QueuePanel({ id, rec }: { id: string; rec?: Rec }) {
  const { data: d, error, reload } = useApi<QueueItemDetail>(`/queue/${encodeURIComponent(id)}`);
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!d) return <Loading />;
  return (
    <>
      <RecommendationCard itemId={d.id} />
      <Card title={`${d.type_label}: ${d.shared ? t("{n} merchants", { n: d.merchants }) : d.merchant_ids[0]}, ${fmtPeriod(d.start_date, d.end_date)}`}>
        {!rec && d.first_action && <p><strong>{t("Do first:")} </strong>{d.first_action}</p>}
        {d.root_cause && <p className="explanation"><strong>{d.rule ? t("Rule:") : t("Root cause:")} </strong>{d.root_cause}</p>}
        <table className="table">
          <thead><tr><th>{t("Merchant")}</th><th>{t("Date")}</th><th>{t("Category")}</th><th>{t("Sub-type")}</th>
            <th>{t("Level")}</th><th className="num">{t("Priority")}</th><th>{t("Explanation")}</th></tr></thead>
          <tbody>
            {d.members.map((m) => (
              <tr key={`${m.merchant_id}-${m.date}`}>
                <td><Link to={m.episode_id ? `/anomalies/${m.episode_id}` : `/merchants/${m.merchant_id}`}><strong>{m.merchant_id}</strong></Link></td>
                <td>{fmtDate(m.date)}</td>
                <td className="muted">{t(m.category)}</td>
                <td className="small">{m.anomaly_subtype.replace(/_/g, " ").toLowerCase()}</td>
                <td><Badge level={m.criticality} /></td>
                <td className="num">{m.severity}</td>
                <td className="small">{m.explanation}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
