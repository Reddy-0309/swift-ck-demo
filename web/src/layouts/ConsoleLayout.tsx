import { Suspense, useEffect, useState } from "react";
import { Navigate, NavLink, Outlet, useLocation } from "react-router-dom";
import { useSession } from "../app/session";
import { BrandGlyph } from "../ui/Brand";
import { Icon, type IconName } from "../ui/icons";
import { initials } from "../ui/kit";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  anyOf?: string[];
  swiftOnly?: boolean;
}

// Grouped by what the person is doing, so a long list reads as a few short ones.
const NAV: { title?: string; items: NavItem[] }[] = [
  {
    items: [
      { to: "/", label: "Home", icon: "home" },
      { to: "/clients", label: "Clients", icon: "building", swiftOnly: true },
    ],
  },
  {
    title: "Learning",
    items: [
      { to: "/learning", label: "Courses", icon: "course", anyOf: ["lms.manage", "lms.report"] },
      { to: "/programmes", label: "Programmes", icon: "grid", anyOf: ["knowledge.read"] },
      { to: "/practice", label: "Practice", icon: "target", anyOf: ["knowledge.read"] },
    ],
  },
  {
    title: "Guidance",
    items: [
      { to: "/knowledge", label: "Knowledge", icon: "book", anyOf: ["knowledge.read"] },
      { to: "/sources", label: "Sources", icon: "upload", anyOf: ["source.upload", "draft.edit"] },
      { to: "/packages", label: "Packages", icon: "package", anyOf: ["package.export", "package.download"] },
    ],
  },
  {
    title: "Understand",
    items: [{ to: "/insights", label: "Insights", icon: "chart", anyOf: ["analytics.view"] }],
  },
  {
    title: "Set up",
    items: [
      { to: "/people", label: "People", icon: "users", anyOf: ["user.manage"] },
      { to: "/settings", label: "Settings", icon: "cog", anyOf: ["lms.manage", "user.manage"] },
      { to: "/catalogue", label: "Catalogue", icon: "checklist", anyOf: ["org.manage"] },
      { to: "/integrations", label: "Integrations", icon: "layers", anyOf: ["host.manage"] },
      { to: "/activity", label: "Activity", icon: "history", anyOf: ["audit.view"] },
    ],
  },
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
  // Esc closes the navigation drawer (tablets in portrait and phones).
  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);
  const location = useLocation();
  const groups = NAV.map((g) => ({
    ...g,
    items: g.items.filter((n) => (!n.swiftOnly || user?.is_swift_staff) && (!n.anyOf || n.anyOf.some((c) => can(c)))),
  })).filter((g) => g.items.length > 0);

  // A page the person may not open (typed or bookmarked address) goes home instead of showing an error.
  const section = "/" + location.pathname.split("/")[1];
  const known = NAV.flatMap((g) => g.items).find((n) => n.to === section && section !== "/");
  const allowed = groups.some((g) => g.items.some((n) => n.to === section));
  if (known && !allowed) return <Navigate to="/" replace />;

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
          {groups.map((g, i) => (
            <div key={g.title ?? i} className="nav-group">
              {g.title && <span className="nav-title">{g.title}</span>}
              {g.items.map((n) => (
                <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
                  <Icon name={n.icon} />
                  {n.label}
                </NavLink>
              ))}
            </div>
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
      <main className="main" id="main">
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
      </main>
    </div>
  );
}
