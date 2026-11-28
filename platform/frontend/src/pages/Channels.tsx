// Payment channels radar (backend: app/channels.py, GET /api/channels/radar; handoff from Adnane, 28 Nov).
// One radar per scope (all merchants or one category): each vertex is one of the last 14 days, one line per payment
// channel. "Unusual" view: radius = 1 - 10^(-rarity / 3.5), so the engine's alert level sits exactly on the 0.9 ring
// and 1.0 is never reached. "Volume" view: each channel's share of the day's accepted payments, scaled to the largest.
import { useState } from "react";
import { PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, ResponsiveContainer, Tooltip } from "recharts";
import { query } from "../api";
import { Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { fmtDate, fmtInt, fmtPct } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";

type Point = { date: string; payments: number; accepted: number; value_dzd: number; acceptance: number | null;
  share: number; usual_share: number | null; rarity: number; radius: number; direction: "up" | "down" | "";
  unusual: boolean; incident: string | null };
type RadarData = {
  scope: string;
  categories: { key: string; merchants: number }[];
  days: { date: string; payments: number; holiday: boolean; incidents: string[] }[];
  alert_radius: number;
  channels: { channel: string; label: string; points: Point[] }[];
  unknown_channel: { date: string; payments: number }[];
  insights: string[];
};

// fixed colour per channel, the same on every scope (red is kept for the alert ring)
const COLOUR: Record<string, string> = { ecom: "#0069b0", pos: "#3c4858", app: "#0f8a7e", nfc: "#c99700", transfer: "#8a94a6" };
const dzd = (v: number) => `${Math.round(v).toLocaleString("en-US").replace(/,/g, " ")} DZD`;

export default function Channels() {
  const [scope, setScope] = useState("");
  const [view, setView] = useState<"rarity" | "share">("rarity");
  const { data, error, reload } = useApi<RadarData>(`/channels/radar${query({ days: 14, category: scope || undefined })}`,
    { topics: ["tx", "scores"] });
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;

  const byKey: Record<string, Record<string, Point>> = {};
  data.channels.forEach((c) => { byKey[c.channel] = Object.fromEntries(c.points.map((p) => [p.date, p])); });
  const maxShare = Math.max(0.0001, ...data.channels.flatMap((c) => c.points.map((p) => p.share)));
  const rows = data.days.map((d) => {
    const row: Record<string, number | string | boolean> = {
      date: d.date,
      day: `${fmtDate(d.date)}${d.holiday ? ` · ${t("holiday")}` : ""}${d.incidents.length ? " ⚠" : ""}`,
      alert: data.alert_radius,
    };
    data.channels.forEach((c) => {
      const p = byKey[c.channel][d.date];
      row[c.channel] = p ? (view === "rarity" ? p.radius : p.share / maxShare) : 0;
    });
    return row;
  });

  return (
    <div>
      <PageHeader title={t("Payment channels")}
        subtitle={t("Last 14 days, one line per channel. A channel that moves against the others reaches the red ring (the engine's alert level); a day when every channel moves together, like a public holiday, stays inside.")}
        actions={
          <select aria-label={t("Scope")} value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="">{t("All merchants")}</option>
            {data.categories.map((c) => (
              <option key={c.key} value={c.key}>{t(c.key)} ({t(c.merchants > 1 ? "{n} merchants" : "{n} merchant", { n: c.merchants })})</option>
            ))}
          </select>
        } />

      <div className="grid-2-1">
        <Card title={scope ? t(scope) : t("All merchants")}
          actions={<div className="lang-switch" role="group" aria-label={t("View")}>
            <button className={view === "rarity" ? "active" : ""} onClick={() => setView("rarity")}>{t("Unusual (rarity)")}</button>
            <button className={view === "share" ? "active" : ""} onClick={() => setView("share")}>{t("Volume (share)")}</button>
          </div>}>
          {data.channels.length === 0 ? <Empty text={t("No payments in this scope.")} /> : (
            <ResponsiveContainer width="100%" height={460}>
              <RadarChart data={rows} outerRadius="74%" margin={{ top: 8, right: 24, bottom: 8, left: 24 }}>
                <PolarGrid stroke="#e4e7ec" />
                <PolarAngleAxis dataKey="day" tick={{ fontSize: 11, fill: "#5f6b7a" }} />
                <PolarRadiusAxis domain={[0, 1]} tickCount={5} angle={90}
                  tick={{ fontSize: 10, fill: "#98a2b3" }} tickFormatter={(v: number) => (view === "rarity" ? String(v) : "")} />
                {view === "rarity" && (
                  <Radar name={t("Alert level")} dataKey="alert" stroke="#d50000" strokeDasharray="5 4" strokeWidth={1.5}
                    fill="none" fillOpacity={0} dot={false} isAnimationActive={false} />
                )}
                {data.channels.map((c) => (
                  <Radar key={c.channel} name={c.label} dataKey={c.channel} stroke={COLOUR[c.channel] ?? "#5f6b7a"}
                    fill={COLOUR[c.channel] ?? "#5f6b7a"} fillOpacity={0.08} strokeWidth={2} isAnimationActive={false}
                    dot={(props: { cx: number; cy: number; payload: { date: string } }) => {
                      const p = byKey[c.channel][props.payload.date];
                      const hot = view === "rarity" && p?.unusual;
                      return <circle key={`${c.channel}-${props.payload.date}`} cx={props.cx} cy={props.cy} r={hot ? 5 : 2.5}
                        fill={COLOUR[c.channel] ?? "#5f6b7a"} stroke={hot ? "#d50000" : "none"} strokeWidth={hot ? 2 : 0} />;
                    }} />
                ))}
                <Tooltip content={<DayTooltip byKey={byKey} channels={data.channels} />} />
              </RadarChart>
            </ResponsiveContainer>
          )}
          <div className="legend">
            {data.channels.map((c) => <span key={c.channel}><i className="sw" style={{ background: COLOUR[c.channel] }} />{c.label}</span>)}
            {view === "rarity" && <span><i className="sw sw-alert-ring" />{t("Alert level")}</span>}
            <span className="muted">⚠ {t("network incident")}</span>
          </div>
        </Card>

        <Card title={t("What to focus on")}>
          <ul className="factors">{data.insights.map((s) => <li key={s}>{s}</li>)}</ul>
          {data.unknown_channel.length > 0 && (
            <p className="small muted">{t("{n} payments with no channel recorded (data quality).",
              { n: fmtInt(data.unknown_channel.reduce((a, x) => a + x.payments, 0)) })}</p>
          )}
        </Card>
      </div>

      <Card title={t("Channels over the last 14 days")}>
        <table className="table">
          <thead><tr><th>{t("Channel")}</th><th className="num">{t("Payments")}</th><th className="num">{t("Accepted value")}</th>
            <th className="num">{t("Acceptance")}</th><th className="num">{t("Unusual days")}</th></tr></thead>
          <tbody>{data.channels.map((c) => {
            const n = c.points.reduce((a, p) => a + p.payments, 0);
            const acc = c.points.reduce((a, p) => a + p.accepted, 0);
            const unusual = c.points.filter((p) => p.unusual).length;
            return (
              <tr key={c.channel}>
                <td><i className="sw" style={{ background: COLOUR[c.channel], marginRight: 8 }} />{c.label}</td>
                <td className="num">{fmtInt(n)}</td>
                <td className="num">{dzd(c.points.reduce((a, p) => a + p.value_dzd, 0))}</td>
                <td className="num">{n ? fmtPct(acc / n) : "–"}</td>
                <td className={`num ${unusual ? "bad" : ""}`}>{unusual}</td>
              </tr>
            );
          })}</tbody>
        </table>
      </Card>
    </div>
  );
}

/** One day: every channel with payments, accepted, value, acceptance, share vs usual and how rare the day is. */
function DayTooltip({ active, payload, byKey, channels }: {
  active?: boolean; payload?: { payload: { date: string; day: string } }[];
  byKey: Record<string, Record<string, Point>>; channels: RadarData["channels"];
}) {
  if (!active || !payload?.length) return null;
  const date = payload[0].payload.date;
  return (
    <div className="radar-tip">
      <strong>{payload[0].payload.day}</strong>
      {channels.map((c) => {
        const p = byKey[c.channel][date];
        if (!p) return null;
        return (
          <div key={c.channel} className={p.unusual ? "radar-tip-hot" : ""}>
            <span className="radar-tip-name"><i className="sw" style={{ background: COLOUR[c.channel] }} />{c.label}
              {p.direction && p.unusual ? (p.direction === "up" ? " ▲" : " ▼") : ""}</span>
            <span>{t("{n} payments, {a} accepted", { n: fmtInt(p.payments), a: fmtInt(p.accepted) })} · {dzd(p.value_dzd)}
              {p.acceptance !== null && <> · {t("acceptance {v}", { v: fmtPct(p.acceptance) })}</>}</span>
            <span className="muted">{t("share {s} vs {u} usually", { s: fmtPct(p.share), u: p.usual_share !== null ? fmtPct(p.usual_share) : "–" })}
              {p.rarity > 0 && <> · {t("about 1 in {n} days", { n: fmtInt(Math.round(10 ** p.rarity)) })}</>}
              {p.incident && <> · <strong>{p.incident}</strong></>}</span>
          </div>
        );
      })}
    </div>
  );
}
