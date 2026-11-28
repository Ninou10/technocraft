// Look ahead (spec E1, branch 'forecast'): next 7 days network-wide, per category and per merchant, with calibrated
// 80% ranges, and the backtest that says how far to trust it. Logic: platform/backend/app/forecast.py.
import { useState } from "react";
import { Link } from "react-router-dom";
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { query } from "../api";
import { Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { fmtDate, fmtDzd, fmtInt, fmtPct } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";

type Point = { date: string; forecast: number; lo: number; hi: number; holiday: boolean };
type Wape = { forecast: number | null; same_weekday_last_week: number | null; last_7_days_average: number | null };
type LookAheadData = {
  target: "tx_count" | "value_accepted";
  origin: string;
  horizon_days: number;
  network: { history: { date: string; actual: number }[]; forecast: Point[] };
  categories: { category: string; next_7_days: number; last_7_days: number | null }[];
  merchants: { merchant_id: string; category: string; next_7_days: number; range: [number, number]; last_7_days: number;
    usual_week: number | null; change_vs_last_week: number | null; short_history: boolean; holiday_ahead: boolean }[];
  no_forecast: string[];
  notable_days: { date: string; kind: "holiday" | "peak" | "quiet"; change: number }[];
  backtest: { merchant: Wape; network: Wape; scored_days: number; origins: number;
    coverage_80: { merchant: number | null; network: number | null } };
  method: { level_days: number; factor_days: number; holiday_factor: number; holiday_days_measured: number;
    coverage_target: number };
  merchant?: { merchant_id: string; history: { date: string; actual: number; anomaly: boolean }[]; forecast: Point[]; short_history: boolean };
};

const NOTABLE: Record<string, string> = { holiday: "Public holiday", peak: "Busier than the week's average", quiet: "Quieter than the week's average" };

export default function LookAhead() {
  const [target, setTarget] = useState<"tx_count" | "value_accepted">("tx_count");
  const [merchant, setMerchant] = useState<string>("");
  const { data, error, reload } = useApi<LookAheadData>(`/forecast${query({ target, merchant_id: merchant || undefined })}`,
    { topics: ["tx", "scores"] });
  const fmt = (v: number) => (target === "tx_count" ? fmtInt(Math.round(v)) : fmtDzd(v));
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;

  const b = data.backtest;
  const series = [
    ...data.network.history.map((h) => ({ date: h.date, actual: h.actual })),
    ...data.network.forecast.map((f) => ({ date: f.date, forecast: f.forecast, band: [f.lo, f.hi] as [number, number] })),
  ];
  const better = (w: Wape) => w.forecast !== null && w.same_weekday_last_week !== null && w.last_7_days_average !== null
    && w.forecast < Math.min(w.same_weekday_last_week, w.last_7_days_average);

  return (
    <div>
      <PageHeader title={t("Look ahead: next 7 days")}
        subtitle={t("Forecast from {d}: each merchant's usual level × its category's weekday pattern (× public holidays). Ranges hold the real value 8 times out of 10.", { d: fmtDate(data.origin) })}
        actions={<div className="lang-switch" role="group" aria-label={t("Measure")}>
          <button className={target === "tx_count" ? "active" : ""} onClick={() => setTarget("tx_count")}>{t("Payments")}</button>
          <button className={target === "value_accepted" ? "active" : ""} onClick={() => setTarget("value_accepted")}>{t("Accepted value")}</button>
        </div>} />

      <div className="grid-2-1">
        <Card title={t("Network: last 4 weeks and next 7 days")}>
          <ResponsiveContainer width="100%" height={300}>
            <ComposedChart data={series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="#eceef2" vertical={false} />
              <XAxis dataKey="date" tickFormatter={fmtDate} tick={{ fontSize: 11, fill: "#5f6b7a" }} tickLine={false} minTickGap={24} />
              <YAxis tick={{ fontSize: 11, fill: "#5f6b7a" }} tickLine={false} axisLine={false} width={64}
                tickFormatter={(v) => (target === "tx_count" ? fmtInt(v) : `${Math.round(v / 1e6)} M`)} />
              <Tooltip labelFormatter={fmtDate} formatter={(v: number | [number, number]) => (Array.isArray(v) ? `${fmt(v[0])} – ${fmt(v[1])}` : fmt(v))}
                contentStyle={{ fontSize: 12, borderRadius: 6 }} />
              <Area dataKey="band" name={t("80% range")} stroke="none" fill="#e3eef8" />
              <Line dataKey="actual" name={t("Actual")} stroke="#0069b0" strokeWidth={2} dot={false} />
              <Line dataKey="forecast" name={t("Forecast")} stroke="#0069b0" strokeDasharray="5 4" strokeWidth={2} dot={{ r: 2 }} />
              <ReferenceLine x={data.origin} stroke="#98a2b3" strokeDasharray="3 3" label={{ value: t("today"), position: "insideTopRight", fill: "#5f6b7a", fontSize: 11 }} />
              {data.network.forecast.filter((f) => f.holiday).map((f) => (
                <ReferenceLine key={f.date} x={f.date} stroke="#ffd600" strokeWidth={3} />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
          <div className="legend">
            <span><i className="sw sw-accent" />{t("Actual")}</span>
            <span><i className="sw sw-dash" />{t("Forecast")}</span>
            <span><i className="sw" style={{ background: "#e3eef8", height: 8 }} />{t("80% range")}</span>
          </div>
        </Card>

        <Card title={t("Days to prepare for")}>
          {data.notable_days.length === 0 ? <Empty text={t("No unusual day expected: a regular week.")} /> : (
            <ul className="factors">{data.notable_days.map((n) => (
              <li key={n.date}><strong>{fmtDate(n.date)}</strong> · {t(NOTABLE[n.kind])} ({n.change > 0 ? "+" : ""}{fmtPct(n.change, 0)})</li>
            ))}</ul>
          )}
          <h3>{t("How far to trust it")}</h3>
          <p className="small">{t("Backtest: from {o} past dates, the next 7 days were forecast with past data only and compared with what happened ({n} merchant-days, outage days left out).", { o: b.origins, n: fmtInt(b.scored_days) })}</p>
          <table className="table">
            <thead><tr><th>{t("Average error")}</th><th className="num">{t("Network")}</th><th className="num">{t("Per merchant")}</th></tr></thead>
            <tbody>
              <tr className="row-primary"><td>{t("This forecast")}</td><td className="num">{fmtPct(b.network.forecast)}</td><td className="num">{fmtPct(b.merchant.forecast)}</td></tr>
              <tr><td>{t("Same weekday last week")}</td><td className="num">{fmtPct(b.network.same_weekday_last_week)}</td><td className="num">{fmtPct(b.merchant.same_weekday_last_week)}</td></tr>
              <tr><td>{t("Average of the last 7 days")}</td><td className="num">{fmtPct(b.network.last_7_days_average)}</td><td className="num">{fmtPct(b.merchant.last_7_days_average)}</td></tr>
            </tbody>
          </table>
          <p className="small muted">
            {better(b.network) && better(b.merchant) ? t("Better than both simple methods at network and merchant level.") : t("Not better than a simple method everywhere: read the ranges, not the single number.")}
            {" "}{t("80% ranges held the real value {m} of the time per merchant and {n} network-wide, on dates not used to set them.", { m: fmtPct(b.coverage_80.merchant, 0), n: fmtPct(b.coverage_80.network, 0) })}
            {" "}{data.method.holiday_days_measured > 0
              ? t("Public holiday effect measured on {n} past day(s): ×{f}.", { n: data.method.holiday_days_measured, f: data.method.holiday_factor.toFixed(2) })
              : t("No past holiday in the data: holiday effect assumed ×{f}.", { f: data.method.holiday_factor.toFixed(2) })}
          </p>
        </Card>
      </div>

      <div className="grid-2">
        <Card title={t("By merchant category, next 7 days")}>
          <table className="table">
            <thead><tr><th>{t("Category")}</th><th className="num">{t("Last 7 days")}</th><th className="num">{t("Next 7 days")}</th><th className="num">{t("Change")}</th></tr></thead>
            <tbody>{data.categories.map((c) => {
              const ch = c.last_7_days ? (c.next_7_days - c.last_7_days) / c.last_7_days : null;
              return (<tr key={c.category}><td>{t(c.category)}</td><td className="num">{c.last_7_days !== null ? fmt(c.last_7_days) : "–"}</td>
                <td className="num">{fmt(c.next_7_days)}</td><td className="num">{ch === null ? "–" : `${ch > 0 ? "+" : ""}${fmtPct(ch, 0)}`}</td></tr>);
            })}</tbody>
          </table>
        </Card>

        <Card title={t("Merchants, next 7 days")} actions={<span className="muted small">{t("Largest expected drops first")}</span>}>
          <div className="attention">
            <table className="table table-hover">
              <thead><tr><th>{t("Merchant")}</th><th className="num">{t("Next 7 days")}</th><th className="num">{t("80% range")}</th><th className="num">{t("vs last week")}</th></tr></thead>
              <tbody>{data.merchants.map((m) => (
                <tr key={m.merchant_id} onClick={() => setMerchant(m.merchant_id)} className={merchant === m.merchant_id ? "row-primary" : ""}>
                  <td><strong>{m.merchant_id}</strong> <span className="muted small">{t(m.category)}</span>
                    {m.short_history && <span className="tag">{t("short history")}</span>}{m.holiday_ahead && <span className="tag">{t("holiday ahead")}</span>}</td>
                  <td className="num">{fmt(m.next_7_days)}</td>
                  <td className="num muted">{fmt(m.range[0])} – {fmt(m.range[1])}</td>
                  <td className={`num ${m.change_vs_last_week !== null && m.change_vs_last_week <= -0.2 ? "bad" : ""}`}>
                    {m.change_vs_last_week === null ? "–" : `${m.change_vs_last_week > 0 ? "+" : ""}${fmtPct(m.change_vs_last_week, 0)}`}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          {data.no_forecast.length > 0 && <p className="small muted">{t("Too little history to forecast: {m}", { m: data.no_forecast.join(", ") })}</p>}
        </Card>
      </div>

      {data.merchant && (
        <Card title={t("{m}: last 4 weeks and next 7 days", { m: data.merchant.merchant_id })}
          actions={<Link to={`/merchants/${data.merchant.merchant_id}`}>{t("Merchant view")}</Link>}>
          <ResponsiveContainer width="100%" height={240}>
            <ComposedChart data={[...data.merchant.history.map((h) => ({ date: h.date, actual: h.actual })),
              ...data.merchant.forecast.map((f) => ({ date: f.date, forecast: f.forecast, band: [f.lo, f.hi] as [number, number] }))]}
              margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="#eceef2" vertical={false} />
              <XAxis dataKey="date" tickFormatter={fmtDate} tick={{ fontSize: 11, fill: "#5f6b7a" }} tickLine={false} minTickGap={24} />
              <YAxis tick={{ fontSize: 11, fill: "#5f6b7a" }} tickLine={false} axisLine={false} width={64} />
              <Tooltip labelFormatter={fmtDate} contentStyle={{ fontSize: 12, borderRadius: 6 }} />
              <Area dataKey="band" name={t("80% range")} stroke="none" fill="#e3eef8" />
              <Line dataKey="actual" name={t("Actual")} stroke="#0069b0" strokeWidth={2} dot={false} />
              <Line dataKey="forecast" name={t("Forecast")} stroke="#0069b0" strokeDasharray="5 4" strokeWidth={2} dot={{ r: 2 }} />
              <ReferenceLine x={data.origin} stroke="#98a2b3" strokeDasharray="3 3" />
            </ComposedChart>
          </ResponsiveContainer>
          {data.merchant.short_history && <p className="small muted">{t("Short history: the range is wide on purpose.")}</p>}
        </Card>
      )}
    </div>
  );
}
