import { NavLink, Outlet } from "react-router-dom";
import { useAuth, useFilters } from "../context";
import { fmtPeriod } from "../format";

const NAV = [
  { to: "/", label: "Results", end: true },
  { to: "/overview", label: "Overview" },
  { to: "/incidents", label: "What first" },
  { to: "/anomalies", label: "Anomalies" },
  { to: "/rules", label: "Business rules" },
  { to: "/merchants", label: "Merchants" },
  { to: "/transactions", label: "Transactions" },
];

export default function Layout() {
  const { user, signOut } = useAuth();
  const { meta } = useFilters();
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">S</div>
          <div>
            <div className="brand-name">SATIM</div>
            <div className="brand-sub">Payment Anomaly Intelligence</div>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              {n.label}
            </NavLink>
          ))}
          {user?.role === "admin" && (
            <>
              <div className="nav-section">Data & settings</div>
              <NavLink to="/data" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                Load data
              </NavLink>
              <NavLink to="/admin" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                Administration
              </NavLink>
            </>
          )}
        </nav>
        <div className="sidebar-foot">
          <div className="user">
            <div className="user-name">{user?.username}</div>
            <div className="user-role">{user?.role === "admin" ? "Administrator" : "Analyst"}</div>
          </div>
          <button className="btn btn-ghost" onClick={signOut}>
            Sign out
          </button>
        </div>
      </aside>
      <div className="main">
        <FilterBar />
        <main className="content" key={`${meta?.dataset}|${meta?.date_max}|${meta?.last_run?.finished_at}`}>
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
    <div className="filterbar">
      <div className="filter">
        <label htmlFor="f-start">From</label>
        <input id="f-start" type="date" value={start} min={meta?.date_min || undefined} max={end || undefined}
          onChange={(e) => setFilters({ start: e.target.value })} />
      </div>
      <div className="filter">
        <label htmlFor="f-end">To</label>
        <input id="f-end" type="date" value={end} min={start || undefined} max={meta?.date_max || undefined}
          onChange={(e) => setFilters({ end: e.target.value })} />
      </div>
      <div className="filter">
        <label htmlFor="f-cat">Category</label>
        <select id="f-cat" value={filters.category} onChange={(e) => setFilters({ category: e.target.value })}>
          <option value="">All categories</option>
          {meta?.categories.map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
      <div className="filter">
        <label htmlFor="f-ch">Channel</label>
        <select id="f-ch" value={filters.channel} onChange={(e) => setFilters({ channel: e.target.value })}>
          <option value="">All channels</option>
          {meta?.channels.map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
      <div className="filterbar-info">
        {meta?.dataset && <span className="muted">Data: <strong>{meta.dataset}</strong></span>}
        {isDefault ? (
          <span className="muted">Monitoring period {start && end && fmtPeriod(start, end)}</span>
        ) : (
          <button className="btn btn-link" onClick={resetPeriod}>Back to monitoring period</button>
        )}
        {meta?.pipeline_running && <span className="pill">Data refresh in progress</span>}
      </div>
    </div>
  );
}
