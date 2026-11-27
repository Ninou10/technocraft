import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { query } from "../api";
import { Card, Empty, ErrorBox, Loading, PageHeader, Pagination } from "../components/ui";
import { useFilters } from "../context";
import { fmtInt } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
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
  })}`, { topics: ["tx"], start, end, category: filters.category, merchant: merchant || undefined });
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next);
  };

  return (
    <div>
      <PageHeader title={t("Transactions")} subtitle={t("Transaction records. Card numbers are never stored nor displayed.")} />
      <Card>
        <div className="toolbar">
          <select aria-label={t("Merchant")} value={merchant} onChange={(e) => set("merchant_id", e.target.value)}>
            <option value="">{t("All merchants")}</option>
            {meta?.merchants.map((m) => <option key={m}>{m}</option>)}
          </select>
          <select aria-label={t("Status")} value={status} onChange={(e) => set("status", e.target.value)}>
            <option value="">{t("All statuses")}</option>
            {meta?.statuses.map((s) => <option key={s} value={s}>{t(s)}</option>)}
          </select>
          {(params.get("start") || params.get("end")) && (
            <span className="pill">{t("Period from link:")} {params.get("start")} → {params.get("end")}
              <button className="btn btn-link" onClick={() => { set("start", ""); set("end", ""); }}>{t("clear")}</button></span>
          )}
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table">
              <thead><tr><th>{t("Date & time")}</th><th>{t("Merchant")}</th><th>{t("Category")}</th><th>{t("Channel")}</th><th>{t("Status")}</th><th className="num">{t("Amount (DZD)")}</th></tr></thead>
              <tbody>
                {data.items.map((r) => (
                  <tr key={r.id}>
                    <td className="mono">{r.ts.replace("T", " ")}{r.source === "live" && <span className="tag-live" title={t("Read from the bank database (real-time)")}>{t("live")}</span>}</td>
                    <td><Link to={`/merchants/${r.merchant_id}`}>{r.merchant_id}</Link></td>
                    <td className="muted">{t(r.category)}</td>
                    <td>{t(r.channel)}</td>
                    <td><span className={`status status-${r.status.toLowerCase()}`}>{t(r.status)}</span></td>
                    <td className="num">{r.amount === null ? <span className="muted">{t("invalid")}</span> : fmtInt(r.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty text={t("No transaction matches these filters.")} />}
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </Card>
    </div>
  );
}
