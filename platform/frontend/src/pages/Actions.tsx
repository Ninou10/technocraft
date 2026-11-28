// Action list: every recommendation as a work list, filtered by owner and by operator state, escalations first.
// Operator state (who handled it) comes from POST /api/recommendations/{id}/state; recovery stays data-only.
import { useState } from "react";
import { Link } from "react-router-dom";
import { query } from "../api";
import { OperatorChip, RecommendationCard, RecSummary } from "../components/Recommendation";
import { Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Rec } from "../types";

const OWNER_FILTER: Record<string, string> = {
  satim_ops: "SATIM operations", acquiring_bank: "Acquiring bank", merchant_relations: "Merchant relations",
  analyst: "Analyst",
};
const STATE_FILTER: Record<string, string> = {
  NEW: "Not handled yet", ACKNOWLEDGED: "Acknowledged", DONE: "Done", NOT_USEFUL: "Not relevant",
};

function itemLink(id: string): string {
  if (id.startsWith("LIFE-")) return `/merchants/${id.replace(/^LIFE-/, "")}`;
  if (/^MER-\d+-E\d+$/.test(id)) return `/anomalies/${id}`;
  return "/queue";
}

export default function Actions() {
  const { filters } = useFilters();
  const [owner, setOwner] = useState("");
  const [state, setState] = useState("NEW");
  const [open, setOpen] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi<{ items: Rec[] }>(`/recommendations${query({
    start: filters.start, end: filters.end, operator_state: state,
  })}`, { topics: ["scores"], start: filters.start, end: filters.end });
  const items = (data?.items ?? [])
    .filter((r) => !owner || r.owner === owner)
    .sort((a, b) => Number(!!b.escalate?.needed) - Number(!!a.escalate?.needed));   // escalations first, else queue order
  const escalated = items.filter((r) => r.escalate?.needed).length;

  return (
    <div>
      <PageHeader title={t("Action list")}
        subtitle={t("What each team has to do, in queue order. Escalations come first.")} />
      <Card>
        <div className="toolbar">
          <select aria-label={t("Owner")} value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">{t("All owners")}</option>
            {Object.entries(OWNER_FILTER).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
          </select>
          <select aria-label={t("Handling")} value={state} onChange={(e) => setState(e.target.value)}>
            <option value="">{t("Any handling state")}</option>
            {Object.entries(STATE_FILTER).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
          </select>
          {escalated > 0 && <span className="note">{t("{n} to escalate", { n: escalated })}</span>}
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table table-hover">
              <thead><tr><th className="num">#</th><th>{t("Next action")}</th><th>{t("Handling")}</th><th>{t("Action")}</th><th>{t("Item")}</th></tr></thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.item_id} onClick={() => setOpen(open === r.item_id ? null : r.item_id)} className={open === r.item_id ? "row-primary" : ""}>
                    <td className="num">{r.rank ?? "–"}</td>
                    <td><RecSummary rec={r} />{r.escalate?.needed && <span className="tag">{t("escalate")}</span>}</td>
                    <td><OperatorChip state={r.operator_state} /></td>
                    <td>{r.action}</td>
                    <td><Link to={itemLink(r.item_id)} onClick={(e) => e.stopPropagation()} className="mono small">{r.item_id}</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length === 0 && <Empty text={t("Nothing to do for these filters.")} />}
          </div>
        )}
      </Card>
      {open && <RecommendationCard itemId={open} />}
    </div>
  );
}
