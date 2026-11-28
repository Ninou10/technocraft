import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate, fmtDzd, fmtInt, fmtPct } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { MerchantRow, Period } from "../types";

// life cycle watch (ai_engine/models/lifecycle.py): information, never an alert
const LIFECYCLE: Record<string, string> = {
  WATCH: "N11 churn risk: watch", AT_RISK: "N11 churn risk: at risk", STOPPED: "N11 churn risk: stopped",
  NEW: "N3 new merchant, unusual profile",
};

export default function Merchants() {
  const { filters } = useFilters();
  const nav = useNavigate();
  const [search, setSearch] = useState("");
  const { data, error, loading, reload } = useApi<{ period: Period; items: MerchantRow[] }>(`/merchants${query({
    start: filters.start, end: filters.end, category: filters.category, channel: filters.channel,
  })}`, { topics: ["tx", "scores"], start: filters.start, end: filters.end, category: filters.category });
  const items = (data?.items || []).filter((m) => m.id.toLowerCase().includes(search.trim().toLowerCase()));

  return (
    <div>
      <PageHeader title={t("Merchants")} subtitle={t("Activity and anomaly status of every merchant for the selected period.")} />
      <Card>
        <div className="toolbar">
          <input type="search" placeholder={t("Search merchant (e.g. MER-1741)")} value={search}
            onChange={(e) => setSearch(e.target.value)} maxLength={16} />
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table table-hover">
              <thead>
                <tr><th>{t("Status")}</th><th>{t("Merchant")}</th><th>{t("Category")}</th><th className="num">{t("Transactions")}</th>
                  <th className="num">{t("Accepted value")}</th><th className="num">{t("Rejection")}</th><th className="num">{t("Episodes")}</th><th>{t("Last anomaly")}</th><th>{t("Life cycle")}</th></tr>
              </thead>
              <tbody>
                {items.map((m) => (
                  <tr key={m.id} onClick={() => nav(`/merchants/${m.id}`)}>
                    <td><Badge level={m.worst_criticality} /></td>
                    <td><strong>{m.id}</strong></td>
                    <td className="muted">{t(m.category)}</td>
                    <td className="num">{fmtInt(m.transactions)}</td>
                    <td className="num">{fmtDzd(m.value)}</td>
                    <td className="num">{fmtPct(m.rejection_rate)}</td>
                    <td className="num">{m.episodes || "–"}</td>
                    <td>{m.last_anomaly ? fmtDate(m.last_anomaly) : "–"}</td>
                    <td title={m.lifecycle_detail}>{m.lifecycle_status ? <span className="tag">{t(LIFECYCLE[m.lifecycle_status] ?? m.lifecycle_status)}</span> : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length === 0 && <Empty text={t("No merchant matches.")} />}
          </div>
        )}
      </Card>
    </div>
  );
}
