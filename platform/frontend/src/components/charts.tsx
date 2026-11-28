import {
  Area, Bar, CartesianGrid, ComposedChart, Line, ReferenceArea, ReferenceLine, ResponsiveContainer, Scatter, Tooltip, XAxis,
  YAxis,
} from "recharts";
import { fmtDate, fmtInt, fmtPct } from "../format";
import { t } from "../i18n";
import { ContextDay } from "../types";

// SATIM palette (docs/ui/SATIM_UI_BRIEF.md): activity in charcoal, everything else grey, anomalies in SATIM red so the
// red always means "look here"; network incidents marked on the time axis in the dark satim.dz red.
const C = { accent: "#0069b0", accentSoft: "#e3eef8",   // SATIM blue line + soft fill, as in the Stitch design
  grid: "#eceef2", muted: "#98a2b3", alert: "#d50000", reference: "#5f6b7a",
  marker: "#a20000" };
const axis = { fontSize: 11, fill: "#5f6b7a" };

export function NetworkTrend({ data, markers = [] }: {
  data: { date: string; transactions: number; rejection_rate: number; anomalies: number }[];
  markers?: { date: string; label: string }[];
}) {
  return (
    <ResponsiveContainer width="100%" height={330}>
      <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="date" tickFormatter={fmtDate} tick={axis} tickLine={false} axisLine={{ stroke: C.grid }} minTickGap={24} />
        <YAxis yAxisId="tx" tick={axis} tickLine={false} axisLine={false} width={44} />
        <YAxis yAxisId="rate" orientation="right" tick={axis} tickLine={false} axisLine={false} width={44}
          tickFormatter={(v) => fmtPct(v, 0)} />
        <YAxis yAxisId="anom" hide domain={[0, (max: number) => Math.max(4, max * 3)]} />
        <Tooltip labelFormatter={fmtDate} formatter={(v: number, name: string) =>
          name === t("Rejection rate") ? fmtPct(v) : fmtInt(v)} contentStyle={{ fontSize: 12, borderRadius: 6 }} />
        <Bar yAxisId="anom" dataKey="anomalies" name={t("Anomalous merchants")} fill={C.alert} opacity={0.55} barSize={6} />
        {markers.filter((m) => data.some((d) => d.date === m.date)).map((m) => (
          <ReferenceLine key={m.date} yAxisId="tx" x={m.date} stroke={C.marker} strokeDasharray="3 3"
            label={{ value: m.label, position: "insideTopLeft", fill: C.marker, fontSize: 11 }} />
        ))}
        <Area yAxisId="tx" type="monotone" dataKey="transactions" name={t("Transactions")} stroke={C.accent} fill={C.accentSoft}
          strokeWidth={2} />
        <Line yAxisId="rate" type="monotone" dataKey="rejection_rate" name={t("Rejection rate")} stroke={C.reference}
          strokeDasharray="4 3" dot={false} strokeWidth={1.5} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function MerchantActivity({ data, highlight }: { data: ContextDay[]; highlight?: { start: string; end: string } }) {
  const points = data.map((d) => ({ ...d, alert: d.is_anomaly ? d.transactions : null }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <ComposedChart data={points} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="date" tickFormatter={fmtDate} tick={axis} tickLine={false} axisLine={{ stroke: C.grid }} minTickGap={24} />
        <YAxis tick={axis} tickLine={false} axisLine={false} width={36} allowDecimals={false} />
        <Tooltip labelFormatter={fmtDate} formatter={(v: number) => fmtInt(v)} contentStyle={{ fontSize: 12, borderRadius: 6 }} />
        {highlight && <ReferenceArea x1={highlight.start} x2={highlight.end} fill={C.alert} fillOpacity={0.07} />}
        <Line type="monotone" dataKey="expected" name={t("Usual level")} stroke={C.muted} strokeDasharray="5 4" dot={false} strokeWidth={1.5} />
        <Line type="monotone" dataKey="transactions" name={t("Transactions")} stroke={C.accent} dot={false} strokeWidth={2} />
        <Scatter dataKey="alert" name={t("Anomalous day")} fill={C.alert} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function RejectionChart({ data }: { data: ContextDay[] }) {
  return (
    <ResponsiveContainer width="100%" height={200}>
      <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid stroke={C.grid} vertical={false} />
        <XAxis dataKey="date" tickFormatter={fmtDate} tick={axis} tickLine={false} axisLine={{ stroke: C.grid }} minTickGap={24} />
        <YAxis tick={axis} tickLine={false} axisLine={false} width={40} tickFormatter={(v) => fmtPct(v, 0)} />
        <Tooltip labelFormatter={fmtDate} formatter={(v: number) => fmtPct(v)} contentStyle={{ fontSize: 12, borderRadius: 6 }} />
        <Line type="monotone" dataKey="reference_rejection_rate" name={t("Usual rate")} stroke={C.muted} strokeDasharray="5 4" dot={false} />
        <Line type="monotone" dataKey="rejection_rate" name={t("Rejection rate")} stroke={C.accent} dot={false} strokeWidth={2} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
