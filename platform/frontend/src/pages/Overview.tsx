import { useNavigate } from "react-router-dom";
import { query } from "../api";
import { NetworkTrend } from "../components/charts";
import { Badge, Bar, Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { change, fmtDzd, fmtInt, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { BreakdownRow, Overview as OverviewData } from "../types";

export default function Overview() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  const { data, error, loading, reload } = useApi<OverviewData>(
    `/overview${query({ start: filters.start, end: filters.end, category: filters.category, channel: filters.channel })}`);

  if (meta && !meta.data_ready) return <Loading text="Data is being prepared by the pipeline. This takes a few secondsâ€¦" />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;

  const k = data.kpis, p = data.previous_kpis;
  const crit = data.anomalies.by_criticality;
  return (
    <div className={loading ? "dim" : ""}>
      <PageHeader title="Network overview"
        subtitle={<>{fmtPeriod(data.period.start, data.period.end)} Â· compared with {fmtPeriod(data.previous_period.start, data.previous_period.end)}</>} />

      <div className="kpi-grid">
        <Kpi label="Transactions (payments)" value={fmtInt(k.transactions)} delta={change(k.transactions, p.transactions)} />
        <Kpi label="Merchant-days analysed" value={fmtInt(data.anomalies.merchant_days)}
          hint={`${data.anomalies.anomalous_days} anomalous`} onClick={() => nav("/")} />
        <Kpi label="Accepted payment value" value={fmtDzd(k.value)} delta={change(k.value, p.value)} />
        <Kpi label="Rejection rate" value={fmtPct(k.rejection_rate)} delta={k.rejection_rate - p.rejection_rate}
          deltaKind="pts" invert />
                <Kpi label="Anomaly episodes" value={fmtInt(data.anomalies.episodes)}
          hint={`${crit.CRITICAL || 0} critical Â· ${crit.HIGH || 0} high`} onClick={() => nav("/anomalies")} />
      </div>

      <div className="grid-2-1">
        <Card title="Daily activity" actions={<Legend />}>
          <NetworkTrend data={data.trend} />
        </Card>
        <Card title="Needs attention" actions={<button className="btn btn-link" onClick={() => nav("/anomalies")}>All anomalies</button>}>
          {data.priority.length === 0 ? <Empty text="No anomaly in this period." /> : (
            <ul className="attention">
              {data.priority.map((e) => (
                <li key={e.id} onClick={() => nav(`/anomalies/${e.id}`)}>
                  <div className="attention-top">
                    <Badge level={e.criticality} />
                    <span className="attention-type">{e.type_label}</span>
                  </div>
                  <div className="attention-meta">
                    <strong>{e.merchant_id}</strong> Â· {e.category} Â· {fmtPeriod(e.start_date, e.end_date)}
                    {e.impact_dzd > 0 && <> Â· {fmtDzd(e.impact_dzd)} at risk</>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid-2">
        <Breakdown title="By payment channel" rows={data.by_channel} />
        <Breakdown title="By merchant category" rows={data.by_category} />
      </div>
    </div>
  );
}

function Legend() {
  return (
    <div className="legend">
      <span><i className="sw sw-accent" />Transactions</span>
      <span><i className="sw sw-dash" />Rejection rate</span>
      <span><i className="sw sw-alert" />Anomalous merchants</span>
    </div>
  );
}

function Breakdown({ title, rows }: { title: string; rows: BreakdownRow[] }) {
  const max = Math.max(...rows.map((r) => r.transactions), 0);
  return (
    <Card title={title}>
      <table className="table">
        <thead>
          <tr><th>{title.includes("channel") ? "Channel" : "Category"}</th><th className="num">Transactions</th><th /><th className="num">Value</th><th className="num">Rejection</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td>{r.key}</td>
              <td className="num">{fmtInt(r.transactions)}</td>
              <td className="bar-cell"><Bar value={r.transactions} max={max} /></td>
              <td className="num">{fmtDzd(r.value)}</td>
              <td className="num">{fmtPct(r.rejection_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <Empty text="No transactions for these filters." />}
    </Card>
  );
}
