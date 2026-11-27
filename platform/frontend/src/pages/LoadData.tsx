import { ChangeEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { Card, ErrorBox, PageHeader } from "../components/ui";
import { useFilters } from "../context";
import { fmtInt, fmtPeriod } from "../format";
import { useApi } from "../hooks";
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

  useEffect(() => {
    if (phase !== "scoring") return;
    const t = setInterval(async () => {
      const runs = await api<Run[]>("/admin/runs").catch(() => []);
      const last = runs[0];
      if (last && last.status !== "running") {
        clearInterval(t);
        setRun(last);
        setPhase(last.status === "success" ? "done" : "failed");
        if (last.status !== "success") setError(last.message);
        resetPeriod();
        reloadMeta();
        datasets.reload();
      }
    }, 1000);
    return () => clearInterval(t);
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
      await api("/admin/datasets", { method: "POST", body: form });
      setPhase("scoring");
    } catch (e) {
      setError((e as Error).message);
      setPhase("failed");
    }
  }

  async function activate(id: number) {
    setError(null);
    try {
      await api(`/admin/datasets/${id}/activate`, { method: "POST" });
      setPhase("scoring");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const busy = phase === "uploading" || phase === "scoring";
  return (
    <div>
      <PageHeader title="Load data" subtitle={<>Currently analysed: <strong>{meta?.dataset || "–"}</strong>
        {meta?.monitoring_start && meta.date_max && <> · {fmtPeriod(meta.monitoring_start, meta.date_max)}</>}</>} />
      <div className="grid-2-1">
        <Card title="Upload new transactions">
          <ol className="steps">
            <li className={file ? "done" : "current"}>Choose a transactions file (CSV or Excel .xlsx)</li>
            <li className={phase === "uploading" ? "current" : ["scoring", "done"].includes(phase) ? "done" : ""}>Upload and check the file</li>
            <li className={phase === "scoring" ? "current" : phase === "done" ? "done" : ""}>Clean the data and run the anomaly model</li>
            <li className={phase === "done" ? "done" : ""}>Dashboard updated</li>
          </ol>
          <div className="upload">
            <input ref={input} type="file" onChange={choose} disabled={busy}
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" />
            <button className="btn btn-primary" onClick={submit} disabled={!file || busy}>
              {phase === "uploading" ? "Uploading…" : phase === "scoring" ? "Analysing…" : "Upload and analyse"}
            </button>
          </div>
          {file && phase === "idle" && <p className="muted small">{file.name} · {(file.size / 1024).toFixed(0)} KB</p>}
          {error && <ErrorBox message={error} />}
          {phase === "done" && run && (
            <div className="result">
              <strong>Analysis complete.</strong> {fmtInt(run.n_transactions)} transactions scored (history included) ·{" "}
              {fmtInt(run.n_anomaly_days)} anomalous merchant-days · {fmtInt(run.n_episodes)} episodes.
              <div className="result-actions">
                <button className="btn btn-primary" onClick={() => nav("/")}>Open the dashboard</button>
                <button className="btn" onClick={() => nav("/anomalies")}>See the anomalies</button>
              </div>
            </div>
          )}
        </Card>

        <Card title="Expected file format">
          <p className="small">CSV or Excel (.xlsx, first sheet), same format as the official files: one row per transaction, with these columns:</p>
          <ul className="columns">{COLUMNS.map((c) => <li key={c} className="mono">{c}</li>)}</ul>
          <p className="muted small">
            Dates as <span className="mono">YYYY-MM-DD HH:MM:SS</span> (Excel date cells also work). Statuses: Accepted, Declined, Cancelled, Refunded. Max 50 MB.
            The official training history is used as each merchant's reference; new merchants are compared with their category.
            Card numbers are removed during cleaning and never stored in the platform database.
          </p>
        </Card>
      </div>

      <Card title="Datasets">
        <table className="table">
          <thead><tr><th>File</th><th>Period</th><th className="num">Rows</th><th className="num">Merchants</th><th>Uploaded by</th><th /></tr></thead>
          <tbody>
            <tr>
              <td>Official test file <span className="muted small">(X_test_transactions.csv)</span></td>
              <td>–</td><td className="num">–</td><td className="num">–</td><td className="muted">organisers</td>
              <td className="num">{datasets.data?.official_active ? <span className="pill">Active</span> :
                <button className="btn btn-link" disabled={busy} onClick={() => activate(0)}>Use this data</button>}</td>
            </tr>
            {datasets.data?.items.map((d) => (
              <tr key={d.id}>
                <td>{d.filename}</td><td>{fmtPeriod(d.date_min, d.date_max)}</td>
                <td className="num">{fmtInt(d.rows)}</td><td className="num">{fmtInt(d.merchants)}</td><td>{d.uploaded_by}</td>
                <td className="num">{d.is_active ? <span className="pill">Active</span> :
                  <button className="btn btn-link" disabled={busy} onClick={() => activate(d.id)}>Use this data</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
