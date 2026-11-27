import { ChangeEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { Card, ErrorBox, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtInt, fmtPeriod } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { checkLive, useLive } from "../live";
import { Dataset, Run } from "../types";

const COLUMNS = ["merchant_id", "masked_pan", "transaction_date", "amount", "payment_channel", "transaction_status", "merchant_category"];
type Phase = "idle" | "uploading" | "scoring" | "done" | "failed";

export default function LoadData() {
  const nav = useNavigate();
  const { meta, reloadMeta, resetPeriod } = useFilters();
  const datasets = useApi<{ official_active: boolean; items: Dataset[] }>("/admin/datasets");
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [liveStopped, setLiveStopped] = useState(false);
  const liveConfigured = useLive((s) => !!s?.configured);
  const liveOn = useLive((s) => !!s?.enabled);

  useEffect(() => {
    if (phase !== "scoring") return;
    const timer = setInterval(async () => {
      const runs = await api<Run[]>("/admin/runs").catch(() => []);
      const last = runs[0];
      if (last && last.status !== "running") {
        clearInterval(timer);
        setRun(last);
        setPhase(last.status === "success" ? "done" : "failed");
        if (last.status !== "success") setError(last.message);
        resetPeriod();
        reloadMeta();
        datasets.reload();
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [phase]); // eslint-disable-line react-hooks/exhaustive-deps

  function choose(e: ChangeEvent<HTMLInputElement>) {
    setFile(e.target.files?.[0] || null);
    setError(null);
    setPhase("idle");
  }

  async function submit() {
    if (!file) return;
    setPhase("uploading");
    setError(null);
    setRun(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await api<{ live_switched_off?: boolean }>("/admin/datasets", { method: "POST", body: form });
      setLiveStopped(!!r.live_switched_off);
      checkLive();
      setPhase("scoring");
    } catch (e) {
      setError((e as Error).message);
      setPhase("failed");
    }
  }

  async function activate(id: number) {
    setError(null);
    try {
      const r = await api<{ live_switched_off?: boolean }>(`/admin/datasets/${id}/activate`, { method: "POST" });
      setLiveStopped(!!r.live_switched_off);
      checkLive();
      setPhase("scoring");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const busy = phase === "uploading" || phase === "scoring";
  return (
    <div>
      <PageHeader title={t("Load data")} subtitle={<>{t("Currently analysed:")} <strong>{meta?.dataset || "–"}</strong>
        {meta?.monitoring_start && meta.date_max && <> · {fmtPeriod(meta.monitoring_start, meta.date_max)}</>}</>} />
      <div className="grid-2-1">
        <Card title={t("Upload new transactions")}>
          <ol className="steps">
            <li className={file ? "done" : "current"}>{t("Choose a transactions file (CSV or Excel .xlsx)")}</li>
            <li className={phase === "uploading" ? "current" : ["scoring", "done"].includes(phase) ? "done" : ""}>{t("Upload and check the file")}</li>
            <li className={phase === "scoring" ? "current" : phase === "done" ? "done" : ""}>{t("Clean the data and run the anomaly model")}</li>
            <li className={phase === "done" ? "done" : ""}>{t("Dashboard updated")}</li>
          </ol>
          <div className="upload">
            <input ref={input} type="file" onChange={choose} disabled={busy} aria-label={t("Transactions file")}
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" />
            <button className="btn btn-primary" onClick={submit} disabled={!file || busy}>
              {phase === "uploading" ? t("Uploading…") : phase === "scoring" ? t("Analysing…") : t("Upload and analyse")}
            </button>
          </div>
          {file && phase === "idle" && <p className="muted small">{file.name} · {(file.size / 1024).toFixed(0)} {t("KB")}</p>}
          {liveConfigured && (phase === "idle" || phase === "failed") && (
            <p className="live-note small">
              <i className={`live-dot ${liveOn ? "" : "live-dot-off"}`} aria-hidden="true" />
              {liveOn
                ? t("Live analysis is on. Loading a file switches it off, so the file is analysed on its own. Switch it back on to return to the live view.")
                : t("Live analysis is off: the file is analysed on its own, without the bank's transactions.")}
            </p>
          )}
          {liveStopped && phase !== "idle" && (
            <p className="live-note small"><i className="live-dot live-dot-off" aria-hidden="true" />
              {t("Live analysis was switched off so this file is analysed on its own. Switch it back on (top bar or Parameters) to return to the live view.")}</p>
          )}
          {error && <ErrorBox message={error} />}
          {phase === "done" && run && (
            <div className="result">
              <strong>{t("Analysis complete.")}</strong>{" "}
              {t("{tx} transactions analysed · {days} anomalous merchant-days · {ep} episodes.", {
                tx: fmtInt(run.n_transactions), days: fmtInt(run.n_anomaly_days), ep: fmtInt(run.n_episodes) })}
              <div className="result-actions">
                <button className="btn btn-primary" onClick={() => nav("/")}>{t("Open the dashboard")}</button>
                <button className="btn" onClick={() => nav("/anomalies")}>{t("See the anomalies")}</button>
              </div>
            </div>
          )}
        </Card>

        <Card title={t("Expected file format")}>
          <p className="small">{t("CSV or Excel (.xlsx, first sheet), same format as the official files: one row per transaction, with these columns:")}</p>
          <ul className="columns">{COLUMNS.map((c) => <li key={c} className="mono">{c}</li>)}</ul>
          <p className="muted small">
            {t("Dates as YYYY-MM-DD HH:MM:SS (Excel date cells also work). Statuses: Accepted, Declined, Cancelled, Refunded. Max 50 MB.")}{" "}
            {t("The official training history is used as each merchant's reference; new merchants are compared with their category.")}{" "}
            {t("Card numbers are removed during cleaning and never stored in the platform database.")}
          </p>
        </Card>
      </div>

      <Card title={t("Datasets")}>
        <table className="table">
          <thead><tr><th>{t("File")}</th><th>{t("Period")}</th><th className="num">{t("Rows")}</th><th className="num">{t("Merchants")}</th><th>{t("Uploaded by")}</th><th /></tr></thead>
          <tbody>
            <tr>
              <td>{t("Official test file")} <span className="muted small">(X_test_transactions.csv)</span></td>
              <td>–</td><td className="num">–</td><td className="num">–</td><td className="muted">{t("organisers")}</td>
              <td className="num">{datasets.data?.official_active ? <span className="pill">{t("Active")}</span> :
                <button className="btn btn-link" disabled={busy} onClick={() => activate(0)}>{t("Use this data")}</button>}</td>
            </tr>
            {datasets.data?.items.map((d) => (
              <tr key={d.id}>
                <td>{d.filename}</td><td>{fmtPeriod(d.date_min, d.date_max)}</td>
                <td className="num">{fmtInt(d.rows)}</td><td className="num">{fmtInt(d.merchants)}</td><td>{d.uploaded_by}</td>
                <td className="num">{d.is_active ? <span className="pill">{t("Active")}</span> :
                  <button className="btn btn-link" disabled={busy} onClick={() => activate(d.id)}>{t("Use this data")}</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
