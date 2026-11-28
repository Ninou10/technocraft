import { useNavigate } from "react-router-dom";
import { query } from "../api";
import { NetworkTrend } from "../components/charts";
import LiveNote from "../components/LiveNote";
import { RecStatusChip } from "../components/Recommendation";
import { Badge, Bar, Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { change, fmtDzd, fmtInt, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { BreakdownRow, Overview as OverviewData, Rec } from "../types";

export default function Overview() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  const { data, error, loading, reload } = useApi<OverviewData>(
    `/overview${query({ start: filters.start, end: filters.end, category: filters.category, channel: filters.channel })}`,
    { topics: ["tx", "scores"], start: filters.start, end: filters.end, category: filters.category });
  const { data: recs } = useApi<{ items: Rec[] }>(`/recommendations${query({ start: filters.start, end: filters.end })}`,
    { topics: ["scores"], start: filters.start, end: filters.end });

  if (meta && !meta.data_ready) return <Loading text={t("Data is being prepared by the pipeline. This takes a few seconds…")} />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;

  const k = data.kpis, p = data.previous_kpis;
  const crit = data.anomalies.by_criticality;
  return (
    <div className={loading ? "dim" : ""}>
      <PageHeader title={t("Network overview")}
        subtitle={<>{fmtPeriod(data.period.start, data.period.end)}
          {data.previous_period && <> · {t("compared with")} {fmtPeriod(data.previous_period.start, data.previous_period.end)}</>}</>} />
      <LiveNote />
      <ActNow recs={recs?.items ?? []} />

      <div className="kpi-grid">
        <Kpi label={t("Transactions (payments)")} value={fmtInt(k.transactions)} delta={p ? change(k.transactions, p.transactions) : null}
          spark={data.trend.map((d) => d.transactions)} />
        <Kpi label={t("Merchant-days analysed")} value={fmtInt(data.anomalies.merchant_days)}
          hint={t("{n} anomalous", { n: data.anomalies.anomalous_days })} onClick={() => nav("/anomalies")} />
        <Kpi label={t("Accepted payment value")} value={fmtDzd(k.value)} delta={p ? change(k.value, p.value) : null} />
        <Kpi label={t("Rejection rate")} value={fmtPct(k.rejection_rate)} delta={p ? k.rejection_rate - p.rejection_rate : null}
          deltaKind="pts" invert spark={data.trend.map((d) => d.rejection_rate)} />
        <Kpi label={t("Anomaly episodes")} value={fmtInt(data.anomalies.episodes)}
          hint={t("{c} critical · {h} high", { c: crit.CRITICAL || 0, h: crit.HIGH || 0 })} onClick={() => nav("/anomalies")}
          spark={data.trend.map((d) => d.anomalies)} />
      </div>

      <div className="grid-2-1">
        <Card title={t("Daily activity")} actions={<Legend />}>
          <NetworkTrend data={data.trend} markers={(recs?.items ?? []).filter((r) => r.kind === "network" && r.start_date)
            .map((r) => ({ date: r.start_date as string, label: t("Network incident") }))} />
        </Card>
        <Card title={t("Needs attention")} actions={<button className="btn btn-link" onClick={() => nav("/anomalies")}>{t("All anomalies")}</button>}>
          {data.priority.length === 0 ? <Empty text={t("No anomaly in this period.")} /> : (
            <ul className="attention">
              {data.priority.map((e) => (
                <li key={e.id} onClick={() => nav(`/anomalies/${e.id}`)}>
                  <div className="attention-top">
                    <Badge level={e.criticality} />
                    <span className="attention-type">{e.type_label}</span>
                  </div>
                  <div className="attention-meta">
                    <strong>{e.merchant_id}</strong> · {t(e.category)} · {fmtPeriod(e.start_date, e.end_date)}
                    {e.impact_dzd > 0 && <> · {t("{v} at risk", { v: fmtDzd(e.impact_dzd) })}</>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid-2">
        <Breakdown title={t("By payment channel")} head={t("Channel")} rows={data.by_channel} />
        <Breakdown title={t("By merchant category")} head={t("Category")} rows={data.by_category} />
      </div>
    </div>
  );
}

// First 10 seconds (B2, SATIM_UI_BRIEF s4): the three things to do now, in the recommendations' order (most urgent
// contact first). Resolved items and digest-only items are left out; the full list is on "What first".
function ActNow({ recs }: { recs: Rec[] }) {
  const nav = useNavigate();
  const top = recs.filter((r) => r.status !== "RESOLVED" && r.contact !== "digest").slice(0, 3);
  if (top.length === 0) return null;
  const open = (r: Rec) => nav(r.item_id.startsWith("MER-") ? `/anomalies/${r.item_id}`
    : r.item_id.startsWith("LIFE-") ? `/merchants/${r.item_id.replace(/^LIFE-/, "")}` : "/queue");
  return (
    <section>
      <div className="act-title">
        <h2>{t("Act now")}</h2>
        <button className="btn btn-link" onClick={() => nav("/queue")}>{t("Full priority queue")}</button>
      </div>
      <div className="act-now">
        {top.map((r) => (
          <div key={r.item_id} className={`act-card lvl-${r.level.toLowerCase()}`} role="button" tabIndex={0}
            onClick={() => open(r)} onKeyDown={(e) => { if (e.key === "Enter") open(r); }}>
            <div className="act-head"><Badge level={r.level} /><RecStatusChip status={r.status} />
              <span className="muted">{(r.merchant_ids ?? []).length > 1
                ? t("{n} merchants", { n: (r.merchant_ids ?? []).length }) : (r.merchant_ids ?? [])[0]}</span></div>
            <div className="act-action">{r.action}</div>
            <div className="act-meta"><strong>{r.owner_label}</strong>{r.deadline_label ? ` · ${r.deadline_label}` : ""}
              {r.dzd_per_hour > 0 && <> · {t("{v} at risk per hour", { v: fmtDzd(r.dzd_per_hour) })}</>}</div>
            {(r.wait_cost_dzd ?? 0) > 0 && <div className="act-cost">{t("Cost of waiting: {v}", { v: fmtDzd(r.wait_cost_dzd ?? 0) })}
              {r.expected_days ? <span className="muted"> · {t("about {n} days if nothing is done", { n: r.expected_days.toFixed(1) })}</span> : null}</div>}
          </div>
        ))}
      </div>
    </section>
  );
}

function Legend() {
  return (
    <div className="legend">
      <span><i className="sw sw-accent" />{t("Transactions")}</span>
      <span><i className="sw sw-dash" />{t("Rejection rate")}</span>
      <span><i className="sw sw-alert" />{t("Anomalous merchants")}</span>
      <span><i className="sw sw-marker" />{t("Network incident")}</span>
    </div>
  );
}

function Breakdown({ title, head, rows }: { title: string; head: string; rows: BreakdownRow[] }) {
  const max = Math.max(...rows.map((r) => r.transactions), 0);
  const worst = rows.length > 1 ? rows.reduce((a, b) => (b.rejection_rate > a.rejection_rate ? b : a)).key : "";
  return (
    <Card title={title}>
      <table className="table">
        <thead>
          <tr><th>{head}</th><th className="num">{t("Transactions")}</th><th /><th className="num">{t("Value")}</th><th className="num">{t("Rejection")}</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td>{t(r.key)}</td>
              <td className="num">{fmtInt(r.transactions)}</td>
              <td className="bar-cell"><Bar value={r.transactions} max={max} alert={r.key === worst} /></td>
              <td className="num">{fmtDzd(r.value)}</td>
              <td className={`num ${r.key === worst ? "bad" : ""}`}>{fmtPct(r.rejection_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <Empty text={t("No transactions for these filters.")} />}
    </Card>
  );
}
