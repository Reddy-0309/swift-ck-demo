import { Suspense, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useSession } from "../app/session";
import { BrandGlyph } from "../ui/Brand";
import { Icon, type IconName } from "../ui/icons";
import { initials } from "../ui/kit";

const NAV: { to: string; label: string; icon: IconName; anyOf?: string[]; swiftOnly?: boolean }[] = [
  { to: "/", label: "Home", icon: "home" },
  { to: "/clients", label: "Clients", icon: "building", swiftOnly: true },
  { to: "/programmes", label: "Programmes", icon: "course", anyOf: ["knowledge.read"] },
  { to: "/knowledge", label: "Knowledge", icon: "book", anyOf: ["knowledge.read"] },
  { to: "/practice", label: "Practice", icon: "target", anyOf: ["knowledge.read"] },
  { to: "/sources", label: "Sources", icon: "upload", anyOf: ["source.upload", "draft.edit"] },
  { to: "/insights", label: "Insights", icon: "chart", anyOf: ["analytics.view"] },
  { to: "/packages", label: "Packages", icon: "package", anyOf: ["package.export", "package.download"] },
  { to: "/catalogue", label: "Catalogue", icon: "checklist", anyOf: ["org.manage"] },
  { to: "/people", label: "People", icon: "users", anyOf: ["user.manage"] },
  { to: "/integrations", label: "Integrations", icon: "layers", anyOf: ["host.manage"] },
  { to: "/activity", label: "Activity", icon: "history", anyOf: ["audit.view"] },
];

export function PageLoading() {
  return (
    <div className="page" role="status">
      <p className="muted">Loading…</p>
    </div>
  );
}

export function ConsoleLayout() {
  const { user, org, orgs, currentOrg, can, signOut, setOrg } = useSession();
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const visible = NAV.filter((n) => (!n.swiftOnly || user?.is_swift_staff) && (!n.anyOf || n.anyOf.some((c) => can(c))));

  return (
    <div className="console">
      <aside className={`sidebar${menuOpen ? " open" : ""}`} onClick={() => setMenuOpen(false)}>
        <div className="brand">
          <span className="brand-mark">
            <BrandGlyph />
          </span>
          <div>
            <strong>Swift Knowledge</strong>
            <span>Swift Solutions</span>
          </div>
        </div>
        {user?.is_swift_staff && (
          <label className="org-switch" onClick={(e) => e.stopPropagation()}>
            <span className="sr-only">Working for client</span>
            <span className="client-dot" style={{ background: currentOrg?.colour }} />
            <select value={org ?? ""} onChange={(e) => setOrg(e.target.value)} aria-label="Working for client">
              {orgs.map((o) => (
                <option key={o.key} value={o.key}>
                  {o.short_name}
                </option>
              ))}
            </select>
          </label>
        )}
        {!user?.is_swift_staff && currentOrg && (
          <div className="org-switch static">
            <span className="client-dot" style={{ background: currentOrg.colour }} />
            <strong>{currentOrg.short_name}</strong>
          </div>
        )}
        <nav className="nav" aria-label="Main">
          {visible.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon name={n.icon} />
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          {user && (
            <div className="me">
              <span className="avatar">{initials(user.display_name)}</span>
              <div>
                <strong>{user.display_name.replace(/\s*\(.*\)/, "")}</strong>
                <span>{user.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</span>
              </div>
            </div>
          )}
          <button type="button" className="side-action" onClick={signOut}>
            <Icon name="switch" size={16} />
            Sign out
          </button>
        </div>
      </aside>
      <div className="main">
        <div className="mobile-bar">
          <button type="button" className="icon-btn" aria-label="Open menu" onClick={() => setMenuOpen(true)}>
            <Icon name="menu" />
          </button>
          <strong>Swift Knowledge</strong>
        </div>
        <Suspense fallback={<PageLoading />}>
          {/* Re-mount pages when the working client changes so no page shows another client's data. */}
          <Outlet key={`${org}:${location.pathname}`} />
        </Suspense>
      </div>
    </div>
  );
}
