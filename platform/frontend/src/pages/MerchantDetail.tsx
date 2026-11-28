import { Link, useNavigate, useParams } from "react-router-dom";
import { query } from "../api";
import { MerchantActivity, RejectionChart } from "../components/charts";
import { MerchantRecommendations } from "../components/Recommendation";
import { Badge, Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtDate, fmtDzd, fmtInt, fmtPct, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { MerchantDetail as Detail } from "../types";

export default function MerchantDetail() {
  const { id } = useParams();
  const { filters } = useFilters();
  const nav = useNavigate();
  const { data: d, error, loading, reload } = useApi<Detail>(
    id ? `/merchants/${encodeURIComponent(id)}${query({ start: filters.start, end: filters.end })}` : null,
    { topics: ["tx", "scores"], merchant: id, start: filters.start, end: filters.end });
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!d) return <Loading />;

  const inPeriod = d.episodes.filter((e) => e.start_date <= d.period.end && e.end_date >= d.period.start);
  return (
    <div className={loading ? "dim" : ""}>
      <div className="crumbs"><Link to="/merchants">{t("Merchants")}</Link> / {d.merchant.id}</div>
      {d.merchant.lifecycle && <p className="note">{d.merchant.lifecycle === "CHURN_RISK" ? t("Churn risk (N11):") : t("New merchant profile (N3):")}{" "}
        {d.merchant.lifecycle_detail}</p>}
      <PageHeader title={d.merchant.id}
        subtitle={<>{t(d.merchant.category)} · {t("active since {d}", { d: fmtDate(d.merchant.first_date) })} · {fmtPeriod(d.period.start, d.period.end)}</>}
        actions={<button className="btn" onClick={() => nav(`/transactions${query({ merchant_id: d.merchant.id, start: d.period.start, end: d.period.end })}`)}>
          {t("Transactions")}</button>} />

      <div className="kpi-grid kpi-grid-4">
        <Kpi label={t("Transactions")} value={fmtInt(d.kpis.transactions)} />
        <Kpi label={t("Accepted payment value")} value={fmtDzd(d.kpis.value)} />
        <Kpi label={t("Rejection rate")} value={fmtPct(d.kpis.rejection_rate)} />
        <Kpi label={t("Anomaly episodes in period")} value={fmtInt(inPeriod.length)} />
      </div>

      <MerchantRecommendations merchantId={d.merchant.id} />

      <div className="grid-2">
        <Card title={t("Daily transactions vs usual level")}>
          <MerchantActivity data={d.daily} />
          <div className="legend">
            <span><i className="sw sw-accent" />{t("Transactions")}</span>
            <span><i className="sw sw-dash" />{t("Usual level")}</span>
            <span><i className="sw sw-alert" />{t("Anomalous day")}</span>
          </div>
        </Card>
        <Card title={t("Rejection rate vs usual rate")}>
          <RejectionChart data={d.daily} />
          <h3>{t("By payment channel")}</h3>
          <table className="table">
            <thead><tr><th>{t("Channel")}</th><th className="num">{t("Transactions")}</th><th className="num">{t("Value")}</th><th className="num">{t("Rejection")}</th></tr></thead>
            <tbody>
              {d.by_channel.map((c) => (
                <tr key={c.key}><td>{t(c.key)}</td><td className="num">{fmtInt(c.transactions)}</td>
                  <td className="num">{fmtDzd(c.value)}</td><td className="num">{fmtPct(c.rejection_rate)}</td></tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>

      <Card title={t("Anomaly history")}>
        {d.episodes.length === 0 ? <Empty text={t("No anomaly detected for this merchant.")} /> : (
          <table className="table table-hover">
            <thead><tr><th>{t("Criticality")}</th><th>{t("Anomaly")}</th><th>{t("Period")}</th><th className="num">{t("Days")}</th><th>{t("Explanation")}</th></tr></thead>
            <tbody>
              {d.episodes.map((e) => (
                <tr key={e.id} onClick={() => nav(`/anomalies/${e.id}`)}>
                  <td><Badge level={e.criticality} /></td><td>{e.type_label}</td>
                  <td>{fmtPeriod(e.start_date, e.end_date)}</td><td className="num">{e.n_days}</td>
                  <td className="small">{e.explanation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
