import { useState } from "react";
import { api } from "../api";
import { fmtInt } from "../format";
import { t } from "../i18n";
import { checkLive, useLive } from "../live";

/**
 * Live analysis On / Off (admin). Off: the bank is no longer read and the screen stays as it is; a file loaded next is
 * analysed on its own. On: back to the live view (the data the feed runs on + every bank transaction read).
 */
export default function LiveSwitch({ withLabel = false, disabled = false }: { withLabel?: boolean; disabled?: boolean }) {
  const enabled = useLive((s) => !!s?.enabled);
  const shown = useLive((s) => !!s?.live_rows_shown);
  const rows = useLive((s) => s?.rows_total ?? 0);
  const base = useLive((s) => s?.base_dataset || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function toggle() {
    if (!enabled && rows > 0 && !shown && !window.confirm(t(
      "Switch live analysis back on? The platform returns to the live view ({base} + {n} bank transactions) and re-analyses it (a few seconds).",
      { base: t(base || "official test file"), n: fmtInt(rows) }))) return;
    setBusy(true);
    setError("");
    try {
      await api("/live/switch", { method: "POST", body: JSON.stringify({ on: !enabled }) });
      [300, 2000, 6000, 15000].forEach((ms) => window.setTimeout(checkLive, ms));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="live-switch">
      <button type="button" role="switch" aria-checked={enabled} className={`switch ${enabled ? "on" : ""}`} disabled={busy || disabled}
        onClick={toggle} aria-label={t("Live analysis")} title={error || (enabled ? t("Switch live analysis off") : t("Switch live analysis on"))}>
        <span />
      </button>
      {withLabel && <span className="switch-label">{enabled ? t("On") : t("Off")}</span>}
      {error && withLabel && <span className="form-error">{error}</span>}
    </span>
  );
}
