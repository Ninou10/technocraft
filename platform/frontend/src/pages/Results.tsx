import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Pagination } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate, fmtDzd, fmtInt, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { Period } from "../types";

type Row = {
  merchant_id: string; date: string; category: string; transactions: number; expected: number | null;
  rejection_rate: number | null; usual_rejection_rate: number | null; median_amount: number | null; usual_median_amount: number | null;
  reference: string; is_anomaly: boolean; anomaly_score: number; type_label: string; criticality: string; episode_id: string;
};
type Results = { period: Period; merchant_days: number; anomalous_days: number; transactions: number; total: number; page: number; page_size: number; items: Row[] };
type HistoryRow = {
  merchant_id: string; category: string; first_date: string; last_date: string; active_days: number; payments: number;
  payments_per_day: number; rejection_rate: number; cancellation_rate: number; median_amount: number | null; value_per_day: number;
};
type History = { period: Period | null; items: HistoryRow[] };

function far(today: number | null, usual: number | null, kind: "ratio" | "points") {
  if (today === null || usual === null || usual === undefined) return false;
  if (kind === "points") return today - usual > 0.1;
  return usual > 0 && (today / usual < 0.6 || today / usual > 1.6);
}

function Compare({ today, usual, fmt, kind }: { today: number | null; usual: number | null; fmt: (v: number | null) => string; kind: "ratio" | "points" }) {
  return (
    <span className={far(today, usual, kind) ? "cmp cmp-far" : "cmp"}>
      <strong>{fmt(today)}</strong>
      <span className="muted"> / {fmt(usual)}</span>
    </span>
  );
}

export default function ResultsPage() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  const [onlyAnomalies, setOnly] = useState(false);
  const [merchant, setMerchant] = useState("");
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<Results>(`/predictions${query({
    start: filters.start, end: filters.end, category: filters.category, merchant_id: merchant,
    only_anomalies: onlyAnomalies ? "true" : undefined, page, page_size: 50,
  })}`);
  const history = useApi<History>(`/predictions/history${query({ merchant_id: merchant })}`);
  const hist = history.data;
  const one = merchant ? hist?.items.find((h) => h.merchant_id === merchant) : undefined;

  return (
    <div>
      <PageHeader title="Results"
        subtitle={<>The model's answer for each merchant on each day, compared with the merchant's history
          {hist?.period && <> ({fmtPeriod(hist.period.start, hist.period.end)})</>}.</>} />

      {data && (
        <div className="kpi-grid kpi-grid-4">
          <div className="kpi"><div className="kpi-label">Merchant-days analysed</div><div className="kpi-value">{fmtInt(data.merchant_days)}</div>
            <div className="kpi-foot"><span className="kpi-hint">{fmtPeriod(data.period.start, data.period.end)}</span></div></div>
          <div className="kpi"><div className="kpi-label">Anomalous</div><div className="kpi-value kpi-alert">{fmtInt(data.anomalous_days)}</div>
            <div className="kpi-foot"><span className="kpi-hint">{fmtPct(data.merchant_days ? data.anomalous_days / data.merchant_days : 0)} of merchant-days</span></div></div>
          <div className="kpi"><div className="kpi-label">Normal</div><div className="kpi-value">{fmtInt(data.merchant_days - data.anomalous_days)}</div>
            <div className="kpi-foot"><span className="kpi-hint">no unusual behaviour</span></div></div>
          <div className="kpi"><div className="kpi-label">History used as reference</div>
            <div className="kpi-value kpi-small">{hist?.period ? fmtPeriod(hist.period.start, hist.period.end) : "–"}</div>
            <div className="kpi-foot"><span className="kpi-hint">{hist ? `${hist.items.length} merchants with history` : ""}</span></div></div>
        </div>
      )}

      {one && (
        <Card title={`${one.merchant_id} · historical profile`} actions={<button className="btn" onClick={() => nav(`/merchants/${one.merchant_id}`)}>Merchant view</button>}>
          <div className="profile">
            <div><span className="muted">Category</span><strong>{one.category}</strong></div>
            <div><span className="muted">History</span><strong>{fmtPeriod(one.first_date, one.last_date)} · {one.active_days} active days</strong></div>
            <div><span className="muted">Payments per day</span><strong>{one.payments_per_day}</strong></div>
            <div><span className="muted">Rejection rate</span><strong>{fmtPct(one.rejection_rate)}</strong></div>
            <div><span className="muted">Typical payment</span><strong>{fmtDzd(one.median_amount)}</strong></div>
            <div><span className="muted">Accepted value per day</span><strong>{fmtDzd(one.value_per_day)}</strong></div>
          </div>
        </Card>
      )}
      {merchant && hist && !one && (
        <Card><p className="muted">{merchant} has no history before this period (new merchant): it is compared with similar merchants of its category.</p></Card>
      )}

      <Card title="Merchant-days">
        <div className="toolbar">
          <select aria-label="Merchant" value={merchant} onChange={(e) => { setMerchant(e.target.value); setPage(1); }}>
            <option value="">All merchants</option>
            {meta?.merchants.map((m) => <option key={m}>{m}</option>)}
          </select>
          <label className="check">
            <input type="checkbox" checked={onlyAnomalies} onChange={(e) => { setOnly(e.target.checked); setPage(1); }} />
            Only anomalous days
          </label>
          <span className="muted small">Values shown as <strong>that day</strong> / usual (from the merchant's history). Large gaps are highlighted.</span>
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table table-hover">
              <thead>
                <tr><th>Date</th><th>Merchant</th><th className="num">Payments</th><th className="num">Rejection rate</th>
                  <th className="num">Typical payment</th><th>Result</th><th>Anomaly</th><th className="num">Score</th></tr>
              </thead>
              <tbody>
                {data.items.map((r) => (
                  <tr key={`${r.merchant_id}-${r.date}`} className={r.is_anomaly ? "row-anomaly" : ""}
                    onClick={() => nav(r.episode_id ? `/anomalies/${r.episode_id}` : `/merchants/${r.merchant_id}`)}>
                    <td>{fmtDate(r.date)}</td>
                    <td><strong>{r.merchant_id}</strong><div className="muted small">{r.category}</div></td>
                    <td className="num"><Compare today={r.transactions} usual={r.expected} fmt={(v) => (v === null ? "–" : fmtInt(v))} kind="ratio" /></td>
                    <td className="num"><Compare today={r.rejection_rate} usual={r.usual_rejection_rate} fmt={(v) => fmtPct(v, 0)} kind="points" /></td>
                    <td className="num"><Compare today={r.median_amount} usual={r.usual_median_amount} fmt={fmtDzd} kind="ratio" /></td>
                    <td>{r.is_anomaly ? <Badge level={r.criticality || "MEDIUM"} /> : <span className="muted">Normal</span>}</td>
                    <td>{r.is_anomaly ? r.type_label : ""}</td>
                    <td className="num">{r.anomaly_score.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty text="No row for these filters." />}
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </Card>

      {!merchant && hist && hist.items.length > 0 && (
        <Card title={`Historical statistics per merchant${hist.period ? ` · ${fmtPeriod(hist.period.start, hist.period.end)}` : ""}`}>
          <table className="table table-hover">
            <thead>
              <tr><th>Merchant</th><th>Category</th><th className="num">Active days</th><th className="num">Payments</th>
                <th className="num">Per day</th><th className="num">Rejection</th><th className="num">Cancellation</th>
                <th className="num">Typical payment</th><th className="num">Value per day</th></tr>
            </thead>
            <tbody>
              {hist.items.map((h) => (
                <tr key={h.merchant_id} onClick={() => { setMerchant(h.merchant_id); setPage(1); window.scrollTo({ top: 0 }); }}>
                  <td><strong>{h.merchant_id}</strong></td><td className="muted">{h.category}</td>
                  <td className="num">{h.active_days}</td><td className="num">{fmtInt(h.payments)}</td>
                  <td className="num">{h.payments_per_day}</td><td className="num">{fmtPct(h.rejection_rate)}</td>
                  <td className="num">{fmtPct(h.cancellation_rate)}</td><td className="num">{fmtDzd(h.median_amount)}</td>
                  <td className="num">{fmtDzd(h.value_per_day)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
