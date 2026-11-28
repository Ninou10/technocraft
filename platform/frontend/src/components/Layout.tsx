import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth, useFilters } from "../context";
import { fmtPeriod } from "../format";
import { LangSwitch, t } from "../i18n";
import LiveIndicator from "./LiveIndicator";

// Navigation grouped as in the Stitch design (docs/ui/SATIM_UI_BRIEF.md): Monitor / Act / Data.
type NavItem = { to: string; label: string; icon: keyof typeof ICONS; end?: boolean };
const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
// One page per job: "What first" and "Action list" were merged into Anomalies (same order, status handled there).
  { title: "Monitor", items: [
    { to: "/", label: "Overview", icon: "grid", end: true },
    { to: "/anomalies", label: "Anomalies", icon: "pulse" },
    { to: "/forecast", label: "Look ahead", icon: "trend" },
    { to: "/channels", label: "Payment channels", icon: "radar" },
    { to: "/merchants", label: "Merchants", icon: "store" },
  ] },
  { title: "Data", items: [
    { to: "/reports", label: "Reports", icon: "doc" },
    { to: "/transactions", label: "Transactions", icon: "list" },
    { to: "/rules", label: "Anomaly types", icon: "shield" },
  ] },
];
const ADMIN_ITEMS: NavItem[] = [
  { to: "/data", label: "Load data", icon: "upload" },
  { to: "/settings", label: "Live monitoring", icon: "gear" },
  { to: "/admin", label: "Administration", icon: "users" },
];

// 16px line icons (stroke = currentColor)
const ICONS = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  flag: "M5 21V4m0 0h11l-2 4 2 4H5",
  pulse: "M3 12h4l3-8 4 16 3-8h4",
  trend: "M3 17l6-6 4 4 8-8M15 7h6v6",
  radar: "M12 2l9 6.5-3.5 10.5h-11L3 8.5zM12 7l4.5 3.3-1.8 5.2H9.3L7.5 10.3z",
  check: "M9 11l3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9",
  store: "M3 9l2-5h14l2 5M3 9h18v11H3zM9 20v-6h6v6",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
  doc: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  upload: "M12 16V4m0 0l-4 4m4-4l4 4M4 20h16",
  gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  users: "M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM23 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8",
};

function Icon({ name }: { name: keyof typeof ICONS }) {
  return (
    <svg className="nav-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICONS[name]} /></svg>
  );
}

function NavItems({ items }: { items: NavItem[] }) {
  return (<>
    {items.map((n) => (
      <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
        <Icon name={n.icon} />{t(n.label)}
      </NavLink>
    ))}
  </>);
}

/** "Monitor / What first": section and page of the current route (detail pages keep their list's section). */
function Breadcrumb() {
  const { pathname } = useLocation();
  const all = [...NAV_GROUPS.map((g) => ({ title: g.title, items: g.items })), { title: "Data & settings", items: ADMIN_ITEMS }];
  for (const g of all) {
    const item = g.items.find((n) => (n.end ? pathname === n.to : pathname === n.to || pathname.startsWith(n.to + "/")));
    if (item) return <div className="crumb-bar"><span>{t(g.title)}</span><span className="crumb-sep">/</span><strong>{t(item.label)}</strong></div>;
  }
  return <div className="crumb-bar" />;
}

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
          {NAV_GROUPS.map((g) => (
            <div className="nav-group" key={g.title}>
              <div className="nav-section">{t(g.title)}</div>
              <NavItems items={g.items} />
            </div>
          ))}
          {user?.role === "admin" && (
            <div className="nav-group">
              <div className="nav-section">{t("Data & settings")}</div>
              <NavItems items={ADMIN_ITEMS} />
            </div>
          )}
        </nav>
        <div className="sidebar-foot">
          <div className="avatar" aria-hidden="true">{(user?.username ?? "?").slice(0, 2).toUpperCase()}</div>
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
      <Breadcrumb />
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
