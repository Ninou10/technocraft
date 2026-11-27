import { useNavigate } from "react-router-dom";
import { query } from "../api";
import { NetworkTrend } from "../components/charts";
import LiveNote from "../components/LiveNote";
import { Badge, Bar, Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { change, fmtDzd, fmtInt, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { BreakdownRow, Overview as OverviewData } from "../types";

export default function Overview() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  const { data, error, loading, reload } = useApi<OverviewData>(
    `/overview${query({ start: filters.start, end: filters.end, category: filters.category, channel: filters.channel })}`,
    { topics: ["tx", "scores"], start: filters.start, end: filters.end, category: filters.category });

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
        <Kpi label={t("Transactions (payments)")} value={fmtInt(k.transactions)} delta={p ? change(k.transactions, p.transactions) : null} />
        <Kpi label={t("Merchant-days analysed")} value={fmtInt(data.anomalies.merchant_days)}
          hint={t("{n} anomalous", { n: data.anomalies.anomalous_days })} onClick={() => nav("/anomalies")} />
        <Kpi label={t("Accepted payment value")} value={fmtDzd(k.value)} delta={p ? change(k.value, p.value) : null} />
        <Kpi label={t("Rejection rate")} value={fmtPct(k.rejection_rate)} delta={p ? k.rejection_rate - p.rejection_rate : null}
          deltaKind="pts" invert />
        <Kpi label={t("Anomaly episodes")} value={fmtInt(data.anomalies.episodes)}
          hint={t("{c} critical · {h} high", { c: crit.CRITICAL || 0, h: crit.HIGH || 0 })} onClick={() => nav("/anomalies")} />
      </div>

      <div className="grid-2-1">
        <Card title={t("Daily activity")} actions={<Legend />}>
          <NetworkTrend data={data.trend} />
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

function Legend() {
  return (
    <div className="legend">
      <span><i className="sw sw-accent" />{t("Transactions")}</span>
      <span><i className="sw sw-dash" />{t("Rejection rate")}</span>
      <span><i className="sw sw-alert" />{t("Anomalous merchants")}</span>
    </div>
  );
}

function Breakdown({ title, head, rows }: { title: string; head: string; rows: BreakdownRow[] }) {
  const max = Math.max(...rows.map((r) => r.transactions), 0);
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
              <td className="bar-cell"><Bar value={r.transactions} max={max} /></td>
              <td className="num">{fmtDzd(r.value)}</td>
              <td className="num">{fmtPct(r.rejection_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <Empty text={t("No transactions for these filters.")} />}
    </Card>
  );
}
