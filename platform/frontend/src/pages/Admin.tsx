import { FormEvent, useEffect, useState } from "react";
import { api, User } from "../api";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useAuth, useFilters } from "../context";
import { fmtInt } from "../format";
import { useApi } from "../hooks";
import { Run } from "../types";

const fmtTime = (s: string | null) => (s ? new Date(s.endsWith("Z") || s.includes("+") ? s : `${s}Z`).toLocaleString("en-GB") : "–");

export default function Admin() {
  return (
    <div>
      <PageHeader title="Administration" subtitle="Data pipeline, official submission, accounts and audit trail." />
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
    const t = setInterval(() => { runs.reload(); reloadMeta(); }, 2000);
    return () => clearInterval(t);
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
    <Card title="Data pipeline" actions={<>
      <button className="btn" onClick={download}>Download submission CSV</button>
      <button className="btn btn-primary" onClick={trigger} disabled={running}>{running ? "Running…" : "Run pipeline"}</button>
    </>}>
      <p className="muted small">Cleans the official files, runs the AI engine (statistical engine, logistic regression, autoencoder) and replaces the data shown in the platform. A failed run keeps the previous data.</p>
      {msg && <ErrorBox message={msg} />}
      {runs.error ? <ErrorBox message={runs.error} /> : !runs.data ? <Loading /> : (
        <table className="table">
          <thead><tr><th>#</th><th>Started</th><th>Status</th><th>By</th><th className="num">Transactions</th><th className="num">Episodes</th></tr></thead>
          <tbody>
            {runs.data.map((r) => (
              <tr key={r.id} title={r.message}>
                <td>{r.id}</td><td>{fmtTime(r.started_at)}</td>
                <td><span className={`status status-${r.status === "success" ? "accepted" : r.status === "failed" ? "declined" : "cancelled"}`}>{r.status}</span></td>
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
      setMsg({ ok: true, text: `Account ${form.username} created.` });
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
    <Card title="Accounts">
      {users.data && (
        <table className="table">
          <thead><tr><th>Username</th><th>Role</th><th>Status</th><th /></tr></thead>
          <tbody>
            {users.data.map((u) => (
              <tr key={u.id}>
                <td>{u.username}</td><td>{u.role === "admin" ? "Administrator" : "Analyst"}</td>
                <td>{u.is_active ? "Active" : <span className="muted">Disabled</span>}</td>
                <td className="num">{u.id !== me?.id && (
                  <button className="btn btn-link" onClick={() => toggle(u)}>{u.is_active ? "Disable" : "Enable"}</button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form className="inline-form" onSubmit={create}>
        <input placeholder="Username" value={form.username} pattern="[A-Za-z0-9_.\-]{3,64}" required
          onChange={(e) => setForm({ ...form, username: e.target.value })} />
        <input placeholder="Password (10+ characters)" type="password" value={form.password} minLength={10} maxLength={72} required
          autoComplete="new-password" onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          <option value="analyst">Analyst</option>
          <option value="admin">Administrator</option>
        </select>
        <button className="btn btn-primary">Create account</button>
      </form>
      {msg && <div className={msg.ok ? "form-ok" : "form-error"}>{msg.text}</div>}
    </Card>
  );
}

function Audit() {
  const log = useApi<{ at: string; user_id: number | null; action: string; detail: string; ip: string }[]>("/admin/audit?limit=30");
  return (
    <Card title="Audit trail">
      {!log.data ? <Loading /> : (
        <table className="table">
          <thead><tr><th>When</th><th>Action</th><th>User</th><th>Detail</th><th>IP</th></tr></thead>
          <tbody>
            {log.data.map((a, i) => (
              <tr key={i}><td>{fmtTime(a.at)}</td><td>{a.action.replace(/_/g, " ")}</td><td>{a.user_id ?? "–"}</td>
                <td className="small">{a.detail}</td><td className="mono">{a.ip}</td></tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
