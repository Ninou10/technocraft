import { useNavigate } from "react-router-dom";
import { useAuth } from "../context";
import { fmtDate, fmtTime } from "../format";
import { t } from "../i18n";
import { useLive } from "../live";
import LiveSwitch from "./LiveSwitch";

/** Live feed state in the filter bar, with the On / Off switch for admins. Re-renders only when a shown value changes. */
export default function LiveIndicator() {
  const { user } = useAuth();
  const nav = useNavigate();
  const configured = useLive((s) => !!s?.configured);
  const enabled = useLive((s) => !!s?.enabled);
  const failing = useLive((s) => !!s?.last_error);
  const checked = useLive((s) => s?.last_check_at || "");
  const openDay = useLive((s) => s?.open_day || "");
  if (!configured) return null;

  const admin = user?.role === "admin";
  const state = !enabled ? "off" : failing ? "error" : "on";
  const label = state === "off" ? t("Live off") : state === "error" ? t("Live: connection problem") : t("Live");
  const title = [checked && t("Last check {time}", { time: fmtTime(checked) }),
    openDay && enabled && t("{day} in progress: analysed when the day is complete", { day: fmtDate(openDay) })].filter(Boolean).join(" · ");
  return (
    <span className={`live-pill live-${state}`} title={title}>
      <button type="button" className="live-label" onClick={admin ? () => nav("/settings") : undefined} disabled={!admin}>
        <i className="live-dot" aria-hidden="true" />
        {label}
        {state === "on" && checked && <span className="live-time">{fmtTime(checked)}</span>}
      </button>
      {admin && <LiveSwitch />}
    </span>
  );
}
