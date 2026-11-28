import { useState } from "react";
import { Link } from "react-router-dom";
import { query } from "../api";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Pagination } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { RulesPage } from "../types";

const RULE_LABEL: Record<string, string> = {
  CONTACTLESS_CAP: "Contactless above the cap",
  DOUBLE_RECORD: "Payment recorded twice",
  RETRY_DECLINED: "Declined payment retried",
  ZERO_OR_TINY_AMOUNT: "Zero or tiny amount",
  CATEGORY_AMOUNT_SPIKE: "Amount above the category limit",
  REFUNDS_ABOVE_SALES: "Refunds above the day's sales",
  FOOD_AMOUNT_LIMIT: "Food payment above 25,000 DZD",
};

export default function Rules() {
  const { filters } = useFilters();
  const [rule, setRule] = useState("");
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<RulesPage>(`/rules${query({
    start: filters.start, end: filters.end, rule, page, page_size: 50,
  })}`);

  return (
    <div>
      <PageHeader title={t("Business rules")}
        subtitle={t("Policy checks on single payments. They run beside the anomaly engine and never change the anomaly predictions.")} />
      {data?.findings.map((f) => (
        <Card key={f.rule} title={t("Network finding: {r}", { r: t(RULE_LABEL[f.rule] || f.rule) })}>
          <p className="explanation">{f.text}</p>
        </Card>
      ))}
      <Card>
        <div className="toolbar">
          <select aria-label={t("Rule")} value={rule} onChange={(e) => { setRule(e.target.value); setPage(1); }}>
            <option value="">{t("All rules")}</option>
            {Object.entries(RULE_LABEL).map(([k, v]) => (
              <option key={k} value={k}>{t(v)}{data?.by_rule[k] !== undefined ? ` (${data.by_rule[k]})` : ""}</option>
            ))}
          </select>
        </div>
        {error ? <ErrorBox message={error} onRetry={reload} /> : !data ? <Loading /> : (
          <div className={loading ? "dim" : ""}>
            <table className="table">
              <thead><tr><th>{t("Level")}</th><th>{t("Type")}</th><th>{t("Rule")}</th><th>{t("Merchant")}</th><th>{t("Date")}</th><th className="num">{t("Payments")}</th><th>{t("Detail")}</th></tr></thead>
              <tbody>
                {data.items.map((a) => (
                  <tr key={`${a.rule}-${a.merchant_id}-${a.date}`}>
                    <td><Badge level={a.criticality} /></td>
                    <td className="muted">{a.catalog_id}</td>
                    <td>{t(RULE_LABEL[a.rule] || a.rule)}</td>
                    <td><Link to={`/merchants/${a.merchant_id}`}><strong>{a.merchant_id}</strong></Link></td>
                    <td>{fmtDate(a.date)}</td>
                    <td className="num">{a.n}</td>
                    <td className="small">{a.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.items.length === 0 && <Empty text={t("No rule alert in this period.")} />}
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </Card>
    </div>
  );
}
