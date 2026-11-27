import { FormEvent, useEffect, useState } from "react";
import { api, User } from "../api";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useAuth, useFilters } from "../context";
import { fmtDateTime, fmtInt } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { Run } from "../types";

const RUN_STATUS: Record<string, string> = { success: "success", failed: "failed", running: "running" };
const ACTIONS: Record<string, string> = {
  login: "login", login_failed: "login failed", login_blocked: "login blocked", logout: "logout",
  refresh_reuse_detected: "refresh reuse detected", user_created: "user created", user_updated: "user updated",
  pipeline_run: "pipeline run", dataset_uploaded: "dataset uploaded", dataset_activated: "dataset activated",
  report_generated: "report generated", report_deleted: "report deleted",
  live_source_updated: "live source updated", live_day_closed: "live day closed", live_data_removed: "live data removed",
  live_switched_on: "live switched on", live_switched_off: "live switched off",
};

export default function Admin() {
  return (
    <div>
      <PageHeader title={t("Administration")} subtitle={t("Data pipeline, official submission, accounts and audit trail.")} />
      <div className="grid-2">
        <Pipeline />
        <Users />
      </div>
      <Audit />
    </div>
  );
}

function Pipeline() {
  const { reloadMeta } = useFilters();
  const runs = useApi<Run[]>("/admin/runs");
  const [msg, setMsg] = useState<string | null>(null);
  const running = runs.data?.[0]?.status === "running";

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => { runs.reload(); reloadMeta(); }, 2000);
    return () => clearInterval(timer);
  }, [running]); // eslint-disable-line react-hooks/exhaustive-deps

  async function trigger() {
    setMsg(null);
    try {
      await api("/admin/runs", { method: "POST" });
      setTimeout(runs.reload, 300);
    } catch (e) {
      setMsg((e as Error).message);
    }
  }

  async function download() {
    setMsg(null);
    try {
      const blob = await api<Blob>("/admin/submission");
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: "y_pred_anomalies.csv" });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setMsg((e as Error).message);
    }
  }

  return (
    <Card title={t("Data pipeline")} actions={<>
      <button className="btn" onClick={download}>{t("Download submission CSV")}</button>
      <button className="btn btn-primary" onClick={trigger} disabled={running}>{running ? t("Running…") : t("Run pipeline")}</button>
    </>}>
      <p className="muted small">{t("Cleans the official files, runs the AI engine (statistical engine, logistic regression, autoencoder) and replaces the data shown in the platform. A failed run keeps the previous data.")}</p>
      {msg && <ErrorBox message={msg} />}
      {runs.error ? <ErrorBox message={runs.error} /> : !runs.data ? <Loading /> : (
        <table className="table">
          <thead><tr><th>#</th><th>{t("Started")}</th><th>{t("Status")}</th><th>{t("By")}</th><th className="num">{t("Transactions")}</th><th className="num">{t("Episodes")}</th></tr></thead>
          <tbody>
            {runs.data.map((r) => (
              <tr key={r.id} title={r.message}>
                <td>{r.id}</td><td>{fmtDateTime(r.started_at)}</td>
                <td><span className={`status status-${r.status === "success" ? "accepted" : r.status === "failed" ? "declined" : "cancelled"}`}>{t(RUN_STATUS[r.status] || r.status)}</span></td>
                <td>{r.triggered_by}</td><td className="num">{fmtInt(r.n_transactions)}</td><td className="num">{fmtInt(r.n_episodes)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function Users() {
  const { user: me } = useAuth();
  const users = useApi<User[]>("/admin/users");
  const [form, setForm] = useState({ username: "", password: "", role: "analyst" });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function create(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    try {
      await api("/admin/users", { method: "POST", body: JSON.stringify(form) });
      setMsg({ ok: true, text: t("Account {u} created.", { u: form.username }) });
      setForm({ username: "", password: "", role: "analyst" });
      users.reload();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    }
  }

  async function toggle(u: User) {
    try {
      await api(`/admin/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !u.is_active }) });
      users.reload();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    }
  }

  return (
    <Card title={t("Accounts")}>
      {users.data && (
        <table className="table">
          <thead><tr><th>{t("Username")}</th><th>{t("Role")}</th><th>{t("Status")}</th><th /></tr></thead>
          <tbody>
            {users.data.map((u) => (
              <tr key={u.id}>
                <td>{u.username}</td><td>{u.role === "admin" ? t("Administrator") : t("Analyst")}</td>
                <td>{u.is_active ? t("Active") : <span className="muted">{t("Disabled")}</span>}</td>
                <td className="num">{u.id !== me?.id && (
                  <button className="btn btn-link" onClick={() => toggle(u)}>{u.is_active ? t("Disable") : t("Enable")}</button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form className="inline-form" onSubmit={create}>
        <input placeholder={t("Username")} aria-label={t("Username")} value={form.username} pattern="[A-Za-z0-9_.\-]{3,64}" required
          onChange={(e) => setForm({ ...form, username: e.target.value })} />
        <input placeholder={t("Password (10+ characters)")} aria-label={t("Password")} type="password" value={form.password} minLength={10} maxLength={72} required
          autoComplete="new-password" onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <select aria-label={t("Role")} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          <option value="analyst">{t("Analyst")}</option>
          <option value="admin">{t("Administrator")}</option>
        </select>
        <button className="btn btn-primary">{t("Create account")}</button>
      </form>
      {msg && <div className={msg.ok ? "form-ok" : "form-error"}>{msg.text}</div>}
    </Card>
  );
}

function Audit() {
  const log = useApi<{ at: string; user_id: number | null; action: string; detail: string; ip: string }[]>("/admin/audit?limit=30");
  return (
    <Card title={t("Audit trail")}>
      {!log.data ? <Loading /> : (
        <table className="table">
          <thead><tr><th>{t("When")}</th><th>{t("Action")}</th><th>{t("User")}</th><th>{t("Detail")}</th><th>IP</th></tr></thead>
          <tbody>
            {log.data.map((a, i) => (
              <tr key={i}><td>{fmtDateTime(a.at)}</td><td>{t(ACTIONS[a.action] || a.action.replace(/_/g, " "))}</td><td>{a.user_id ?? "–"}</td>
                <td className="small">{a.detail}</td><td className="mono">{a.ip}</td></tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
