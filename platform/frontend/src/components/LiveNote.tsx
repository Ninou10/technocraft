import { fmtDate, fmtInt } from "../format";
import { t } from "../i18n";
import { useLive } from "../live";

/** "Day in progress" note: its own component, so only it re-renders when the count of today's transactions moves. */
export default function LiveNote() {
  const day = useLive((s) => s?.open_day || "");
  const n = useLive((s) => s?.open_day_transactions ?? 0);
  if (!day) return null;
  return (
    <div className="live-note">
      <i className="live-dot" aria-hidden="true" />
      {t("Live: {day} is in progress ({n} transactions so far). It is analysed for anomalies once the day is complete.",
        { day: fmtDate(day), n: fmtInt(n) })}
    </div>
  );
}
