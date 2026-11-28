import { useNavigate } from "react-router-dom";
import { api, query } from "../api";
import { NetworkTrend } from "../components/charts";
import LiveNote from "../components/LiveNote";
import { Badge, Bar, Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { change, fmtDzd, fmtInt, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { BreakdownRow, Overview as OverviewData, Page, QueueItem, QueueItemDetail, Rec } from "../types";

export default function Overview() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  // a queue item opens its anomaly page (a network incident opens its first merchant, which shows the shared cause)
  const openItem = async (id: string) => {
    try {
      const d = await api<QueueItemDetail>(`/queue/${encodeURIComponent(id)}`);
      const ep = d.members.find((m) => m.episode_id)?.episode_id;
      nav(ep ? `/anomalies/${ep}` : "/anomalies");
    } catch {
      nav("/anomalies");
    }
  };
  const { data, error, loading, reload } = useApi<OverviewData>(
    `/overview${query({ start: filters.start, end: filters.end, category: filters.category, channel: filters.channel })}`,
    { topics: ["tx", "scores"], start: filters.start, end: filters.end, category: filters.category });
  const { data: recs } = useApi<{ items: Rec[] }>(`/recommendations${query({ start: filters.start, end: filters.end })}`,
    { topics: ["scores"], start: filters.start, end: filters.end });
  // top of the priority queue: the engine's anomalies only (rule checks are not detector anomalies)
  const { data: queue } = useApi<Page<QueueItem>>(`/queue${query({ start: filters.start, end: filters.end, page_size: 200 })}`,
    { topics: ["scores"], start: filters.start, end: filters.end });
  const top = (queue?.items ?? []).filter((i) => !i.rule).slice(0, 8);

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
        <Card title={t("Top of the priority queue")} actions={<button className="btn btn-link" onClick={() => nav("/anomalies")}>{t("All anomalies")}</button>}>
          {!queue ? <Loading /> : top.length === 0 ? <Empty text={t("No anomaly in this period.")} /> : (
            <ul className="attention">
              {top.map((q) => (
                <li key={q.id} onClick={() => openItem(q.id)}>
                  <div className="attention-top">
                    <span className="attention-rank">#{q.rank}</span>
                    <Badge level={q.criticality} />
                    <span className="attention-type">{q.type_label}</span>
                    <span className="attention-score">{t("priority {s}", { s: Math.round(q.severity) })}</span>
                  </div>
                  <div className="attention-meta">
                    <strong>{q.shared ? t("{n} merchants", { n: q.merchants }) : q.merchant_ids[0]}</strong> · {fmtPeriod(q.start_date, q.end_date)}
                    {q.impact_dzd > 0 && <> · {t("{v} at risk", { v: fmtDzd(q.impact_dzd) })}</>}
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
