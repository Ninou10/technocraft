import { NavLink, Outlet } from "react-router-dom";
import { useAuth, useFilters } from "../context";
import { fmtPeriod } from "../format";
import { LangSwitch, t } from "../i18n";
import LiveIndicator from "./LiveIndicator";

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/queue", label: "What first" },
  { to: "/actions", label: "Action list" },
  { to: "/anomalies", label: "Anomalies" },
  { to: "/reports", label: "Reports" },
  { to: "/merchants", label: "Merchants" },
  { to: "/rules", label: "Business rules" },
  { to: "/transactions", label: "Transactions" },
];

export default function Layout() {
  const { user, signOut } = useAuth();
  const { meta } = useFilters();
  return (
    <div className="shell">
      <aside className="sidebar no-print">
        <div className="brand">
          <img className="brand-logo" src="/satim-mark.png" alt="" />
          <div>
            <div className="brand-name">SATIM</div>
            <div className="brand-sub">{t("Payment Anomaly Intelligence")}</div>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              {t(n.label)}
            </NavLink>
          ))}
          {user?.role === "admin" && (
            <>
              <div className="nav-section">{t("Data & settings")}</div>
              <NavLink to="/data" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                {t("Load data")}
              </NavLink>
              <NavLink to="/settings" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                {t("Parameters")}
              </NavLink>
              <NavLink to="/admin" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                {t("Administration")}
              </NavLink>
            </>
          )}
        </nav>
        <div className="sidebar-foot">
          <div className="user">
            <div className="user-name">{user?.username}</div>
            <div className="user-role">{user?.role === "admin" ? t("Administrator") : t("Analyst")}</div>
          </div>
          <button className="btn btn-ghost" onClick={signOut}>
            {t("Sign out")}
          </button>
        </div>
      </aside>
      <div className="main">
        <FilterBar />
        <main className="content" key={`${meta?.dataset}|${meta?.last_run?.finished_at}`}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}

function FilterBar() {
  const { meta, filters, setFilters, resetPeriod } = useFilters();
  const defaultStart = meta?.monitoring_start || meta?.date_min || "";
  const start = filters.start || defaultStart;
  const end = filters.end || meta?.date_max || "";
  const isDefault = !filters.start && !filters.end;
  return (
    <div className="filterbar no-print">
      <div className="filter">
        <label htmlFor="f-start">{t("From")}</label>
        <input id="f-start" type="date" value={start} min={meta?.date_min || undefined} max={end || undefined}
          onChange={(e) => setFilters({ start: e.target.value })} />
      </div>
      <div className="filter">
        <label htmlFor="f-end">{t("To")}</label>
        <input id="f-end" type="date" value={end} min={start || undefined} max={meta?.date_max || undefined}
          onChange={(e) => setFilters({ end: e.target.value })} />
      </div>
      <div className="filter">
        <label htmlFor="f-cat">{t("Category")}</label>
        <select id="f-cat" value={filters.category} onChange={(e) => setFilters({ category: e.target.value })}>
          <option value="">{t("All categories")}</option>
          {meta?.categories.map((c) => <option key={c} value={c}>{t(c)}</option>)}
        </select>
      </div>
      <div className="filter">
        <label htmlFor="f-ch">{t("Channel")}</label>
        <select id="f-ch" value={filters.channel} onChange={(e) => setFilters({ channel: e.target.value })}>
          <option value="">{t("All channels")}</option>
          {meta?.channels.map((c) => <option key={c} value={c}>{t(c)}</option>)}
        </select>
      </div>
      <div className="filterbar-info">
        {meta?.dataset && <span className="muted">{t("Data:")} <strong>{t(meta.dataset)}</strong></span>}
        {isDefault ? (
          <span className="muted">{t("Monitoring period")} {start && end && fmtPeriod(start, end)}</span>
        ) : (
          <button className="btn btn-link" onClick={resetPeriod}>{t("Back to monitoring period")}</button>
        )}
        {meta?.pipeline_running && <span className="pill">{t("Data refresh in progress")}</span>}
        <LiveIndicator />
        <LangSwitch />
      </div>
    </div>
  );
}
