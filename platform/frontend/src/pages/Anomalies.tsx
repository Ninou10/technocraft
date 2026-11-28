import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Pagination } from "../components/ui";
import { useFilters } from "../context";
import { fmtDzd, fmtNum, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Episode, Page } from "../types";

export default function Anomalies() {
  const { filters, meta } = useFilters();
  const nav = useNavigate();
  const [criticality, setCriticality] = useState("");
  const [type, setType] = useState("");
  const [merchant, setMerchant] = useState("");
  const [sort, setSort] = useState("severity");
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<Page<Episode>>(`/anomalies${query({
    start: filters.start, end: filters.end, category: filters.category, criticality, anomaly_type: type,
    merchant_id: merchant, sort, page, page_size: 25,
  })}`, { topics: ["scores"], start: filters.start, end: filters.end, category: filters.category });
  const reset = (fn: (v: string) => void) => (v: string) => { fn(v); setPage(1); };

  return (
    <div>
      <PageHeader title={t("Detected anomalies")} subtitle={t("Episodes of unusual merchant activity, most critical first.")} />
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
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table table-hover">
              <thead>
                <tr><th>{t("Criticality")}</th><th>{t("Anomaly")}</th><th>{t("Merchant")}</th><th>{t("Category")}</th><th>{t("Period")}</th>
                  <th className="num">{t("Days")}</th><th className="num">{t("Priority")}</th><th className="num">{t("Payments at risk")}</th></tr>
              </thead>
              <tbody>
                {data.items.map((e) => (
                  <tr key={e.id} onClick={() => nav(`/anomalies/${e.id}`)}>
                    <td><Badge level={e.criticality} /></td>
                    <td>{e.catalog_id && <span className="muted">{e.catalog_id} · </span>}{e.type_label}{e.network_merchants >= 3 && <span className="muted"> · {t("{n} merchants", { n: e.network_merchants })}</span>}</td>
                    <td><strong>{e.merchant_id}</strong></td>
                    <td className="muted">{t(e.category)}</td>
                    <td>{fmtPeriod(e.start_date, e.end_date)}</td>
                    <td className="num">{e.n_days}</td>
                    <td className="num">{e.severity ?? fmtNum(e.score)}</td>
                    <td className="num">{e.impact_dzd > 0 ? fmtDzd(e.impact_dzd) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty text={t("No anomaly matches these filters.")} />}
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </Card>
    </div>
  );
}
