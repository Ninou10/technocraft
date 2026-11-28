import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { fmtDate, fmtDateTime, fmtInt, fmtNum } from "../format";
import { useApi } from "../hooks";
import { t } from "../i18n";
import { checkLive, LiveStatus, useLive } from "../live";
import LiveSwitch from "../components/LiveSwitch";

type Driver = "sqlite" | "postgresql" | "mysql";
type Config = {
  driver: Driver; sqlite_path: string; host: string; port: number | null; database: string; username: string;
  table_name: string; cursor_column: string; interval_seconds: number; enabled: boolean;
  has_password: boolean; saved: boolean; updated_by: string | null; updated_at: string | null;
};
type Form = Omit<Config, "has_password" | "saved" | "updated_by" | "updated_at"> & { password: string; read_existing: boolean };
type TestResult = { ok: boolean; message?: string; rows?: number; first?: string | null; last?: string | null };
type Fetch = { id: number; at: string; status: string; trigger: string; new_rows: number; rejected: number;
  changed_days: number; new_anomalies: number; duration_ms: number; message: string };

const PERIODS = [10, 15, 30, 60, 300, 900, 1800, 3600];
const DRIVERS: Record<Driver, string> = { sqlite: "SQLite file", postgresql: "PostgreSQL", mysql: "MySQL / MariaDB" };
const TRIGGERS: Record<string, string> = { timer: "automatic", manual: "manual", settings: "settings saved", "day closed": "day closed" };
const identity = (f: Pick<Form, "driver" | "sqlite_path" | "host" | "port" | "database" | "table_name" | "cursor_column">) =>
  [f.driver, f.driver === "sqlite" ? f.sqlite_path : `${f.host}:${f.port}/${f.database}`, f.table_name, f.cursor_column].join("|");

function period(s: number) {
  return s < 60 ? t("{n} seconds", { n: s }) : s < 3600 ? t("{n} min", { n: s / 60 }) : t("1 hour");
}

export default function Settings() {
  return (
    <div>
      <PageHeader title={t("Live monitoring")}
        subtitle={t("Read the bank's new transactions automatically and analyse them as they arrive.")} />
      <LiveBanner />
      <div className="grid-2-1">
        <SourceForm />
        <StatusCard />
      </div>
      <History />
    </div>
  );
}

function SourceForm() {
  const cfg = useApi<Config>("/live/config");
  const rowsRead = useLive((s) => s?.rows_total ?? 0);
  const [form, setForm] = useState<Form | null>(null);
  const [test, setTest] = useState<TestResult | null>(null);
  const [busy, setBusy] = useState<"" | "test" | "save">("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (cfg.data && !form) {
      const { has_password, saved, updated_by, updated_at, ...rest } = cfg.data; // eslint-disable-line @typescript-eslint/no-unused-vars
      setForm({ ...rest, password: "", read_existing: true });
    }
  }, [cfg.data]); // eslint-disable-line react-hooks/exhaustive-deps

  if (cfg.error) return <Card title={t("Bank database")}><ErrorBox message={cfg.error} onRetry={cfg.reload} /></Card>;
  if (!form || !cfg.data) return <Card title={t("Bank database")}><Loading /></Card>;
  const set = (patch: Partial<Form>) => { setForm({ ...form, ...patch }); setTest(null); setMsg(null); };
  const body = () => JSON.stringify({ ...form, port: form.port || null, password: form.password || null });
  const newSource = cfg.data.saved && identity(form) !== identity(cfg.data);

  async function runTest() {
    setBusy("test");
    setMsg(null);
    try {
      setTest(await api<TestResult>("/live/test", { method: "POST", body: body() }));
    } catch (e) {
      setTest({ ok: false, message: (e as Error).message });
    } finally {
      setBusy("");
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (newSource && rowsRead > 0 &&
        !window.confirm(t("This is a different source: the {n} transactions read from the current source will be removed from the platform. Continue?", { n: fmtInt(rowsRead) }))) return;
    setBusy("save");
    setMsg(null);
    try {
      const saved = await api<Config>("/live/config", { method: "POST", body: body() });
      setMsg({ ok: true, text: saved.enabled ? t("Saved. Automatic refresh every {p}.", { p: period(saved.interval_seconds) }) : t("Saved. Automatic refresh is off.") });
      setForm((f) => f && { ...f, password: "" });
      cfg.reload();
      checkLive();
      window.setTimeout(checkLive, 2000);
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy("");
    }
  }

  return (
    <Card title={t("Bank database")}>
      <form className="settings-form" onSubmit={save}>
        <label>{t("Database type")}
          <select value={form.driver} onChange={(e) => set({ driver: e.target.value as Driver })}>
            {(Object.keys(DRIVERS) as Driver[]).map((d) => <option key={d} value={d}>{t(DRIVERS[d])}</option>)}
          </select>
        </label>
        {form.driver === "sqlite" ? (
          <label className="wide">{t("Database file")}
            <input value={form.sqlite_path} required placeholder="C:\\bank\\transactions.db" spellCheck={false}
              onChange={(e) => set({ sqlite_path: e.target.value })} />
            <span className="hint">{t("Full path on the server (or relative to platform/backend). Opened read-only.")}</span>
          </label>
        ) : (
          <>
            <label>{t("Host")}<input value={form.host} required placeholder="db.bank.local" spellCheck={false} onChange={(e) => set({ host: e.target.value })} /></label>
            <label>{t("Port")}<input type="number" min={1} max={65535} value={form.port ?? ""} placeholder={form.driver === "mysql" ? "3306" : "5432"}
              onChange={(e) => set({ port: e.target.value ? Number(e.target.value) : null })} /></label>
            <label>{t("Database name")}<input value={form.database} required onChange={(e) => set({ database: e.target.value })} /></label>
            <label>{t("User")}<input value={form.username} autoComplete="off" onChange={(e) => set({ username: e.target.value })} /></label>
            <label className="wide">{t("Password")}
              <input type="password" value={form.password} autoComplete="new-password"
                placeholder={cfg.data.has_password ? t("Saved (leave empty to keep it)") : ""} onChange={(e) => set({ password: e.target.value })} />
              <span className="hint">{t("Stored encrypted on the server, never sent back to the browser. Use an account that can only read this table.")}</span>
            </label>
          </>
        )}
        <label>{t("Table")}<input value={form.table_name} required pattern="[A-Za-z_][A-Za-z0-9_]{0,62}(\.[A-Za-z_][A-Za-z0-9_]{0,62})?"
          spellCheck={false} onChange={(e) => set({ table_name: e.target.value })} /></label>
        <label>{t("Read position column")}<input value={form.cursor_column} required pattern="[A-Za-z_][A-Za-z0-9_]{0,62}" spellCheck={false}
          onChange={(e) => set({ cursor_column: e.target.value })} />
          <span className="hint">{t("A column that grows with each new row (an id, or the insertion time).")}</span>
        </label>
        <p className="hint wide">{t("The table must have the columns of the official files: merchant_id, masked_pan, transaction_date, amount, payment_channel, transaction_status, merchant_category.")}</p>

        <div className="settings-sep wide">{t("Automatic refresh")}</div>
        <label className="check wide">
          <input type="checkbox" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
          {t("Read the new transactions automatically")}
        </label>
        <label>{t("Every")}
          <select value={form.interval_seconds} onChange={(e) => set({ interval_seconds: Number(e.target.value) })}>
            {PERIODS.map((p) => <option key={p} value={p}>{period(p)}</option>)}
          </select>
        </label>
        {(!cfg.data.saved || newSource) && (
          <label className="check wide">
            <input type="checkbox" checked={form.read_existing} onChange={(e) => set({ read_existing: e.target.checked })} />
            {t("Also read the transactions already in the table (otherwise only those added from now on)")}
          </label>
        )}
        {newSource && rowsRead > 0 && <div className="form-error wide">{t("New source: the {n} transactions read from the current source will be removed.", { n: fmtInt(rowsRead) })}</div>}

        <div className="settings-actions wide">
          <button type="button" className="btn" onClick={runTest} disabled={!!busy}>{busy === "test" ? t("Testing…") : t("Test connection")}</button>
          <button className="btn btn-primary" disabled={!!busy}>{busy === "save" ? t("Saving…") : t("Save")}</button>
        </div>
        {test && (test.ok
          ? <div className="form-ok wide">{t("Connected: {n} transactions in the table", { n: fmtInt(test.rows ?? 0) })}
              {test.first && <> ({test.first} → {test.last})</>}. {t("All required columns are present.")}</div>
          : <div className="form-error wide">{test.message}</div>)}
        {msg && <div className={`${msg.ok ? "form-ok" : "form-error"} wide`}>{msg.text}</div>}
        {cfg.data.updated_by && <p className="hint wide">{t("Last saved by {u}, {when}", { u: cfg.data.updated_by, when: fmtDateTime(cfg.data.updated_at) })}</p>}
      </form>
    </Card>
  );
}

function StatusCard() {
  const s = useLive((x) => x); // the same object until something changes: no re-render in between
  const [msg, setMsg] = useState<string | null>(null);
  if (!s) return <Card title={t("Live status")}><Loading /></Card>;

  async function act(path: string, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setMsg(null);
    try {
      await api(path, { method: "POST" });
      [800, 3000, 8000, 20000].forEach((ms) => window.setTimeout(checkLive, ms));
    } catch (e) {
      setMsg((e as Error).message);
    }
  }

  const state = !s.configured ? "none" : !s.enabled ? "off" : s.last_error ? "error" : "on";
  const labels = { none: t("Not configured"), off: t("Off"), error: t("Connection problem"), on: s.busy ? t("Reading…") : t("On") };
  return (
    <Card title={t("Live status")} actions={<span className={`live-pill live-${state === "none" ? "off" : state}`}><i className="live-dot" />{labels[state]}</span>}>
      <dl className="facts">
        <Row k={t("Refresh period")} v={s.configured ? period(s.interval_seconds) : "–"} />
        <Row k={t("Last check")} v={fmtDateTime(s.last_check_at)} />
        <Row k={t("Next check")} v={s.next_check_at ? fmtDateTime(s.next_check_at) : "–"} />
        <Row k={t("Last new transactions")} v={fmtDateTime(s.last_data_at)} />
        <Row k={t("Transactions read")} v={fmtInt(s.rows_total)} />
        <Row k={t("Removed by cleaning")} v={fmtInt(s.rejected_total)} />
        <Row k={t("Latest transaction")} v={s.data_clock || "–"} />
        <Row k={t("Day in progress")} v={s.open_day ? t("{day}: {n} transactions so far", { day: fmtDate(s.open_day), n: fmtInt(s.open_day_transactions) }) : "–"} />
      </dl>
      {s.open_day && <p className="hint">{t("A day is analysed once complete: when transactions of the next day arrive, after midnight for a real-time feed, or when you close it.")}</p>}
      {s.last_error && <ErrorBox message={s.last_error} />}
      {msg && <ErrorBox message={msg} />}
      <div className="settings-actions">
        <button className="btn" disabled={!s.configured || !s.enabled || s.busy} onClick={() => act("/live/fetch")}>{t("Fetch now")}</button>
        {s.open_day && <button className="btn" onClick={() => act("/live/close-day")}>{t("Analyse the day in progress now")}</button>}
        {s.rows_total > 0 && (
          <button className="btn btn-ghost danger" onClick={() => act("/live/reset", t("Remove the {n} transactions read from the bank database and stop the automatic refresh? The loaded file is kept.", { n: fmtInt(s.rows_total) }))}>
            {t("Remove fetched data")}
          </button>
        )}
      </div>
    </Card>
  );
}

/** The one control most people need: live monitoring On / Off, always visible at the top of the page. */
function LiveBanner() {
  const s = useLive((x) => x);
  if (!s) return null;
  const state = !s.configured ? "none" : !s.enabled ? "off" : s.last_error ? "error" : "on";
  const text = state === "none"
    ? t("Not connected yet: fill in the bank database below and save, then switch live monitoring on.")
    : state === "off"
      ? t("Off: the bank is not read and the screens stay as they are.")
      : state === "error"
        ? t("On, but the last read failed: see the error below.")
        : t("On: the platform shows {base} plus the bank's new transactions, read every {p}.",
            { base: t(s.base_dataset || "official test file"), p: period(s.interval_seconds) });
  return (
    <section className={`card live-banner live-banner-${state}`}>
      <div>
        <div className="live-banner-title">{t("Live monitoring")}
          <span className={`live-pill live-${state === "none" ? "off" : state}`}><i className="live-dot" />
            {state === "none" ? t("Not configured") : state === "off" ? t("Off") : state === "error" ? t("Connection problem") : t("On")}</span>
        </div>
        <p className="hint">{text}</p>
      </div>
      <LiveSwitch withLabel disabled={!s.configured} />
    </section>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return <><dt>{k}</dt><dd>{v}</dd></>;
}

function History() {
  const fetches = useApi<Fetch[]>("/live/fetches");
  const last = useLive((s: LiveStatus | null) => s?.last_fetch_id ?? 0);
  useEffect(() => { if (last) fetches.reload(); }, [last]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Card title={t("Recent refreshes")}>
      <p className="hint">{t("Only the refreshes that brought transactions, closed a day or failed are listed.")}</p>
      {fetches.error ? <ErrorBox message={fetches.error} /> : !fetches.data ? <Loading /> : fetches.data.length === 0 ?
        <div className="state">{t("No refresh yet.")}</div> : (
        <table className="table">
          <thead><tr><th>{t("When")}</th><th>{t("Trigger")}</th><th className="num">{t("New transactions")}</th>
            <th className="num">{t("Removed by cleaning")}</th><th className="num">{t("Days re-analysed")}</th>
            <th className="num">{t("New anomalies")}</th><th className="num">{t("Duration")}</th><th>{t("Result")}</th></tr></thead>
          <tbody>
            {fetches.data.map((f) => (
              <tr key={f.id}>
                <td>{fmtDateTime(f.at)}</td><td>{t(TRIGGERS[f.trigger] || f.trigger)}</td>
                <td className="num">{fmtInt(f.new_rows)}</td><td className="num">{fmtInt(f.rejected)}</td>
                <td className="num">{fmtInt(f.changed_days)}</td>
                <td className="num">{f.new_anomalies ? <strong>{fmtInt(f.new_anomalies)}</strong> : 0}</td>
                <td className="num">{t("{n} s", { n: fmtNum(f.duration_ms / 1000, 1) })}</td>
                <td>{f.status === "ok" ? <span className="status status-accepted">{f.message || t("ok")}</span>
                  : <span className="status status-declined" title={f.message}>{t("error")}</span>}
                  {f.status !== "ok" && <span className="small muted"> {f.message}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
