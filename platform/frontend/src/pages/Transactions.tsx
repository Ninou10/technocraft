import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { query } from "../api";
import { Card, Empty, ErrorBox, Loading, PageHeader, Pagination } from "../components/ui";
import { useFilters } from "../context";
import { fmtInt } from "../format";
import { useApi } from "../hooks";
import { Page, TransactionRow } from "../types";

export default function Transactions() {
  const { filters, meta } = useFilters();
  const [params, setParams] = useSearchParams();
  const merchant = params.get("merchant_id") || "";
  const status = params.get("status") || "";
  const start = params.get("start") || filters.start;
  const end = params.get("end") || filters.end;
  const [page, setPage] = useState(1);
  useEffect(() => setPage(1), [merchant, status, start, end, filters.category, filters.channel]);

  const { data, error, loading, reload } = useApi<Page<TransactionRow>>(`/transactions${query({
    start, end, category: filters.category, channel: filters.channel, merchant_id: merchant, status, page, page_size: 50,
  })}`);
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next);
  };

  return (
    <div>
      <PageHeader title="Transactions" subtitle="Transaction records. Card numbers are never stored nor displayed." />
      <Card>
        <div className="toolbar">
          <select aria-label="Merchant" value={merchant} onChange={(e) => set("merchant_id", e.target.value)}>
            <option value="">All merchants</option>
            {meta?.merchants.map((m) => <option key={m}>{m}</option>)}
          </select>
          <select aria-label="Status" value={status} onChange={(e) => set("status", e.target.value)}>
            <option value="">All statuses</option>
            {meta?.statuses.map((s) => <option key={s}>{s}</option>)}
          </select>
          {(params.get("start") || params.get("end")) && (
            <span className="pill">Period from link: {params.get("start")} → {params.get("end")}
              <button className="btn btn-link" onClick={() => { set("start", ""); set("end", ""); }}>clear</button></span>
          )}
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table">
              <thead><tr><th>Date & time</th><th>Merchant</th><th>Category</th><th>Channel</th><th>Status</th><th className="num">Amount (DZD)</th></tr></thead>
              <tbody>
                {data.items.map((t) => (
                  <tr key={t.id}>
                    <td className="mono">{t.ts.replace("T", " ")}</td>
                    <td><Link to={`/merchants/${t.merchant_id}`}>{t.merchant_id}</Link></td>
                    <td className="muted">{t.category}</td>
                    <td>{t.channel}</td>
                    <td><span className={`status status-${t.status.toLowerCase()}`}>{t.status}</span></td>
                    <td className="num">{t.amount === null ? <span className="muted">invalid</span> : fmtInt(t.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty text="No transaction matches these filters." />}
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </Card>
    </div>
  );
}
