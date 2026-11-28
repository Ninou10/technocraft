import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Pagination } from "../components/ui";
import { useFilters } from "../context";
import { fmtDzd, fmtNum, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Episode, LevelShare, OperatorState, Page, Rec } from "../types";

// Handling status (who handled it), the same record as the anomaly page's "What to do" card. A network incident
// is one item: changing it on one member changes it for every merchant of the incident (one ticket, not 29).
const STATE_FILTER: Record<string, string> = {
  NEW: "Not handled yet", ACKNOWLEDGED: "Acknowledged", DONE: "Done", NOT_USEFUL: "Not relevant",
};
const STATE_ACTION: Record<OperatorState, string> = { NEW: "reopen", ACKNOWLEDGED: "ack", DONE: "done", NOT_USEFUL: "not_useful" };

function StatusSelect({ rec, onChanged }: { rec?: Rec; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  if (!rec?.operator_state) return <span className="muted">–</span>;
  const change = async (next: OperatorState) => {
    if (next === rec.operator_state) return;
    let note = "";
    if (next === "NOT_USEFUL") {
      note = (window.prompt(t("Why is it not relevant? (not a real problem / wrong team / already known)")) || "").trim();
      if (!note) return;
    }
    setBusy(true);
    try {
      await api(`/recommendations/${encodeURIComponent(rec.item_id)}/state`, { method: "POST",
        body: JSON.stringify(note ? { state: STATE_ACTION[next], note: note.slice(0, 500) } : { state: STATE_ACTION[next] }) });
      onChanged();
    } catch (e) {
      window.alert(e instanceof Error ? e.message : t("Request failed"));
    } finally {
      setBusy(false);
    }
  };
  return (
    <select className={`status-select st-${rec.operator_state.toLowerCase()}`} aria-label={t("Status")} value={rec.operator_state}
      disabled={busy} onClick={(e) => e.stopPropagation()} onChange={(e) => change(e.target.value as OperatorState)}>
      {Object.entries(STATE_FILTER).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
    </select>
  );
}

// one decimal, in the platform's number style (73.7% / 73,7 %)
const fmtShare = (v: number) => (document.documentElement.lang === "fr" ? `${v.toFixed(1).replace(".", ",")} %` : `${v.toFixed(1)}%`);

const LEVEL_NAME: Record<string, string> = { CRITICAL: "Critical", HIGH: "High", MEDIUM: "Medium", LOW: "Low" };

/** One card per criticality level, in the level's colour: its share of all anomalies (the 4 cards add up to 100%).
 *  Click = show only that level; click again = every level. */
function LevelCards({ shares, selected, onPick }: { shares: LevelShare[]; selected: string; onPick: (level: string) => void }) {
  const total = shares.reduce((n, s) => n + s.count, 0);
  return (
    <div className="level-cards" role="list" aria-label={t("Share of each criticality level")}>
      {shares.map((s) => (
        <button key={s.level} type="button" role="listitem" disabled={!s.count}
          className={`level-card lv-${s.level.toLowerCase()} ${selected === s.level ? "active" : ""}`}
          aria-pressed={selected === s.level} onClick={() => onPick(s.level)}
          title={selected === s.level ? t("Show every level again") : t("Show only this level")}>
          <span className="level-card-name">{t(LEVEL_NAME[s.level])}</span>
          <span className="level-card-pct">{fmtShare(s.share_pct)}</span>
          <span className="level-card-bar"><span style={{ width: `${s.share_pct}%` }} /></span>
          <span className="level-card-count">{t("{n} of {total} anomalies", { n: s.count, total })}</span>
        </button>
      ))}
    </div>
  );
}

export default function Anomalies() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  const [criticality, setCriticality] = useState("");
  const [type, setType] = useState("");
  const [merchant, setMerchant] = useState("");
  const [sort, setSort] = useState("severity");
  const [page, setPage] = useState(1);
  const [state, setState] = useState("");
  const { data, error, loading, reload } = useApi<Page<Episode> & { by_level?: LevelShare[] }>(`/anomalies${query({
    start: filters.start, end: filters.end, category: filters.category, criticality, anomaly_type: type,
    merchant_id: merchant, sort, page: state ? 1 : page, page_size: state ? 200 : 25,
  })}`, { topics: ["scores"], start: filters.start, end: filters.end, category: filters.category });
  const recs = useApi<{ items: Rec[] }>(`/recommendations${query({ start: filters.start, end: filters.end })}`,
    { topics: ["scores"], start: filters.start, end: filters.end });
  const byItem = new Map<string, Rec>();
  for (const r of recs.data?.items ?? []) for (const id of [r.item_id, ...(r.covers ?? [])]) byItem.set(id, r);
  const recOf = (e: Episode) => byItem.get(e.incident_id || e.id);
  const rows = (data?.items ?? []).filter((e) => !state || recOf(e)?.operator_state === state);
  const reset = (fn: (v: string) => void) => (v: string) => { fn(v); setPage(1); };

  return (
    <div>
      <PageHeader title={t("Detected anomalies")} subtitle={t("Every anomaly in priority order (most urgent first). Open one to see what happened and what to do; set its status here or on its page.")} />
      {(data?.by_level ?? []).length > 0 && (
        <LevelCards shares={data!.by_level!} selected={criticality} onPick={(k) => reset(setCriticality)(k === criticality ? "" : k)} />
      )}
      <Card>
        <div className="toolbar">
          <select aria-label={t("Criticality")} value={criticality} onChange={(e) => reset(setCriticality)(e.target.value)}>
            <option value="">{t("All criticality levels")}</option>
            {meta?.criticality_levels.map((c) => <option key={c} value={c}>{t(c.charAt(0) + c.slice(1).toLowerCase())}</option>)}
          </select>
          <select aria-label={t("Type")} value={type} onChange={(e) => reset(setType)(e.target.value)}>
            <option value="">{t("All types")}</option>
            {meta && Object.entries(meta.anomaly_types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select aria-label={t("Merchant")} value={merchant} onChange={(e) => reset(setMerchant)(e.target.value)}>
            <option value="">{t("All merchants")}</option>
            {meta?.merchants.map((m) => <option key={m}>{m}</option>)}
          </select>
          <select aria-label={t("Sort")} value={sort} onChange={(e) => reset(setSort)(e.target.value)}>
            <option value="severity">{t("Most critical first")}</option>
            <option value="recent">{t("Most recent first")}</option>
          </select>
          <select aria-label={t("Status")} value={state} onChange={(e) => reset(setState)(e.target.value)}>
            <option value="">{t("Any status")}</option>
            {Object.entries(STATE_FILTER).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table table-hover">
              <thead>
                <tr><th>{t("Criticality")}</th><th>{t("Anomaly")}</th><th>{t("Merchant")}</th><th>{t("Category")}</th><th>{t("Period")}</th>
                  <th className="num">{t("Days")}</th><th className="num">{t("Priority")}</th><th className="num">{t("Payments at risk")}</th><th>{t("Status")}</th></tr>
              </thead>
              <tbody>
                {rows.map((e) => (
                  <tr key={e.id} onClick={() => nav(`/anomalies/${e.id}`)}>
                    <td><Badge level={e.criticality} /></td>
                    <td>{e.catalog_id && <span className="muted">{e.catalog_id} · </span>}{e.type_label}{e.network_merchants >= 3 && <span className="muted"> · {t("{n} merchants", { n: e.network_merchants })}</span>}</td>
                    <td><strong>{e.merchant_id}</strong></td>
                    <td className="muted">{t(e.category)}</td>
                    <td>{fmtPeriod(e.start_date, e.end_date)}</td>
                    <td className="num">{e.n_days}</td>
                    <td className="num">{e.severity ?? fmtNum(e.score)}
                      {!!e.adjustment && <span className={`adj ${e.adjustment > 0 ? "up" : "down"}`}
                        title={t("({b} before feedback, {a})", { b: e.severity_base ?? "", a: `${e.adjustment > 0 ? "+" : ""}${e.adjustment}` })}>
                        {e.adjustment > 0 ? " ▲" : " ▼"}</span>}</td>
                    <td className="num">{e.impact_dzd > 0 ? fmtDzd(e.impact_dzd) : "–"}</td>
                    <td onClick={(ev) => ev.stopPropagation()}><StatusSelect rec={recOf(e)} onChanged={recs.reload} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length === 0 && <Empty text={t("No anomaly matches these filters.")} />}
            {!state && <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />}
          </div>
        )}
      </Card>
    </div>
  );
}
