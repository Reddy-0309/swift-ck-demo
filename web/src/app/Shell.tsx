import { useMutation, useQuery } from "@tanstack/react-query";
import { LogOut, Menu } from "lucide-react";
import { useEffect, useState, useSyncExternalStore } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { Button, ErrorNotice, Notice } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { day } from "@/lib/format";
import { EnglishOnly, useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { useLook } from "./look";
import { useMe, useSession } from "./session";

interface Item {
  to: string;
  label: Key;
  show: boolean;
}

function useItems(): Item[] {
  const { me, can, away } = useMe();
  // Guides and documents belong to a client, so Swift people see them after they open one.
  const knowledge = away || !me.is_swift;
  return [
    { to: "/", label: "nav.home", show: true },
    { to: "/learn", label: "nav.learn", show: !away },
    { to: "/field", label: "field.title", show: knowledge },
    { to: "/practice", label: "nav.practice", show: !away && can("practice.attempt") },
    { to: "/team", label: "nav.team", show: !away && can("team.view") },
    { to: "/reviews/builds", label: "nav.clientReview", show: can("review.comment") },
    { to: "/projects", label: "nav.projects", show: knowledge && ["project.manage", "start.waive", "storyboard.edit", "qa.signoff", "media.produce"].some(can) },
    { to: "/tasks", label: "nav.tasks", show: knowledge && ["project.manage", "storyboard.edit", "qa.signoff", "media.produce"].some(can) },
    { to: "/past-work", label: "nav.pastWork", show: knowledge && ["project.manage", "storyboard.edit", "qa.signoff", "media.produce"].some(can) },
    { to: "/workbench", label: "nav.workbench", show: knowledge && can("storyboard.edit") },
    { to: "/reviews", label: "nav.reviews", show: knowledge && can("knowledge.read") },
    { to: "/guides", label: "nav.guides", show: knowledge && can("knowledge.read") },
    { to: "/documents", label: "nav.documents", show: knowledge && can("knowledge.read") },
    { to: "/localisation", label: "nav.localisation", show: knowledge && ["language.draft", "language.approve", "media.produce"].some(can) },
    { to: "/assets", label: "nav.assets", show: knowledge && ["asset.manage", "rights.manage", "project.manage", "storyboard.edit", "qa.signoff"].some(can) },
    { to: "/rights", label: "nav.rights", show: knowledge && can("rights.manage") },
    { to: "/needs", label: "nav.needs", show: knowledge && can("knowledge.read") },
    { to: "/packages", label: "nav.packages", show: knowledge && (can("package.export") || can("package.download")) },
    { to: "/hosts", label: "nav.hosts", show: knowledge && can("host.manage") },
    { to: "/scenarios", label: "nav.scenarios", show: knowledge && ["scenario.manage", "version.review"].some(can) },
    { to: "/readiness", label: "nav.readiness", show: knowledge && ["course.manage", "project.manage", "version.review", "analytics.view"].some(can) },
    { to: "/impact", label: "nav.impact", show: knowledge && can("analytics.view") },
    { to: "/courses", label: "nav.courses", show: knowledge && can("course.manage") },
    { to: "/enrolment", label: "nav.enrolment", show: knowledge && can("enrolment.manage") },
    { to: "/sessions", label: "nav.sessions", show: knowledge && (can("session.manage") || can("session.run")) },
    { to: "/grading", label: "nav.grading", show: knowledge && can("assignment.grade") },
    { to: "/engagement", label: "nav.engagement", show: knowledge && (can("course.manage") || can("assignment.grade")) },
    { to: "/awards", label: "nav.awards", show: knowledge && (can("enrolment.manage") || can("analytics.view") || can("course.manage")) },
    { to: "/agreements", label: "nav.agreements", show: knowledge && (can("nda.manage") || can("nda.sign")) },
    { to: "/quotations", label: "nav.quotations", show: knowledge && (can("quote.manage") || can("quote.accept") || can("order.verify")) },
    { to: "/invoices", label: "nav.invoices", show: knowledge && (can("invoice.manage") || can("invoice.view")) },
    { to: "/support", label: "nav.support", show: knowledge && ["ticket.manage", "ticket.raise", "quote.manage", "invoice.manage"].some(can) },
    { to: "/enquiries", label: "nav.enquiries", show: !away && (can("enquiry.manage") || can("org.manage")) },
    { to: "/clients", label: "nav.orgs", show: me.is_swift },
    { to: "/portfolio", label: "nav.portfolio", show: !away && can("portfolio.view") },
    { to: "/billing", label: "nav.billing", show: !away && (can("invoice.manage") || can("billing.approve")) },
    { to: "/usage", label: "nav.usage", show: !away && can("usage.view") },
    { to: "/people", label: "nav.people", show: can("user.manage") },
    { to: "/privacy", label: "nav.privacy", show: can("privacy.request") || can("privacy.manage") },
    { to: "/grievances", label: "nav.grievances", show: can("privacy.request") || can("privacy.manage") },
    { to: "/audit", label: "nav.audit", show: can("audit.view") },
    { to: "/settings", label: "nav.settings", show: can("org.manage") || can("branding.manage") || can("sso.manage") },
    { to: "/account", label: "nav.account", show: true },
  ];
}

const subscribe = (changed: () => void) => {
  addEventListener("online", changed);
  addEventListener("offline", changed);
  return () => {
    removeEventListener("online", changed);
    removeEventListener("offline", changed);
  };
};
export const useOnline = () => useSyncExternalStore(subscribe, () => navigator.onLine);

function usePortal() {
  const { org } = useMe();
  return useQuery({
    queryKey: ["portal", org.id],
    // The address of the logo works for an hour.
    staleTime: 30 * 60_000,
    refetchInterval: 30 * 60_000,
    queryFn: ({ signal }) => unwrap(client.GET("/api/portal", { signal })),
  });
}

/** Always says whose data this is. Swift people work in several clients a day. */
function ClientPlate() {
  const { t } = useI18n();
  const { org, away } = useMe();
  const { leave } = useSession();
  const navigate = useNavigate();
  const go = useMutation({ mutationFn: leave, onSuccess: () => navigate("/clients") });
  const portal = usePortal();
  useLook(org.brand_colour, portal.data?.accent_colour);
  return (
    <div className={away ? "bg-brand text-white" : ""}>
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2">
        <div className="flex min-w-0 items-center gap-3">
          {portal.data?.logo_url && <img src={portal.data.logo_url} alt="" className="h-10 max-w-40 rounded-sm bg-white object-contain p-0.5" />}
          <p className="min-w-0">
          {away && <span className="block text-sm">{t("org.inClient")}</span>}
          <bdi className="text-lg font-bold">{org.name}</bdi>
          </p>
        </div>
        {away && (
          <Button busy={go.isPending} onClick={() => go.mutate()}>
            {t("org.leave")}
          </Button>
        )}
      </div>
      <ErrorNotice error={go.error} />
    </div>
  );
}

/** Shown when another tab moved this session to a different client. */
function MovedNotice() {
  const { t } = useI18n();
  const { org, moved } = useMe();
  const { enter } = useSession();
  const again = useMutation({ mutationFn: () => enter(org.id) });
  if (!moved) return null;
  return (
    <Notice kind="error">
      <p>{t("org.changed")}</p>
      <Button className="mt-2" busy={again.isPending} onClick={() => again.mutate()}>
        {t("org.reopen", { name: org.name })}
      </Button>
    </Notice>
  );
}

/** Some roles get days, not a refusal, to set up a second factor. */
function AuthenticatorNotice() {
  const { t } = useI18n();
  const { me } = useMe();
  if (!me.mfa_due_at) return null;
  return (
    <EnglishOnly>
      <Notice>
        <p>{t("account.mfaDue", { date: day(me.mfa_due_at.slice(0, 10), "en") })}</p>
        <Link to="/account">{t("account.mfaDueLink")}</Link>
      </Notice>
    </EnglishOnly>
  );
}

export function Shell() {
  const { t } = useI18n();
  const { signOut } = useSession();
  const items = useItems();
  const online = useOnline();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const out = useMutation({ mutationFn: signOut });
  // eslint-disable-next-line react-hooks/set-state-in-effect -- close the menu after moving on
  useEffect(() => setOpen(false), [pathname]);

  return (
    <div className="min-h-dvh">
      <a href="#main" className="btn sr-only focus:not-sr-only focus:absolute focus:start-2 focus:top-2 focus:z-10">
        {t("app.skip")}
      </a>
      <header className="no-print border-b border-line bg-surface">
        <ClientPlate />
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-2">
          <Button className="lg:hidden" aria-expanded={open} aria-controls="nav" onClick={() => setOpen(!open)}>
            <Menu aria-hidden className="size-5" />
            {t("app.menu")}
          </Button>
          <nav id="nav" aria-label={t("app.menu")} className={`${open ? "" : "hidden"} order-last w-full lg:order-none lg:block lg:w-auto lg:min-w-0 lg:flex-1`}>
            <ul className="flex flex-col gap-1 lg:flex-row lg:flex-wrap">
              {items
                .filter((i) => i.show)
                .map((i) => (
                  <li key={i.to}>
                    <NavLink
                      to={i.to}
                      end={i.to === "/"}
                      className={({ isActive }) =>
                        `flex min-h-11 items-center border-b-4 px-3 no-underline ${isActive ? "border-accent font-bold text-ink" : "border-transparent text-muted hover:text-ink"}`
                      }
                    >
                      {t(i.label)}
                    </NavLink>
                  </li>
                ))}
            </ul>
          </nav>
          <Button busy={out.isPending} onClick={() => out.mutate()}>
            <LogOut aria-hidden className="size-5 rtl:-scale-x-100" />
            {t("signin.out")}
          </Button>
        </div>
      </header>
      <main id="main" className="mx-auto grid max-w-6xl gap-4 px-4 py-6">
        {!online && <Notice>{t("app.offline")}</Notice>}
        <MovedNotice />
        <AuthenticatorNotice />
        <ErrorNotice error={out.error} />
        <Outlet />
      </main>
    </div>
  );
}

/** Wraps screens that are not translated yet. */
export function AdminArea() {
  return (
    <EnglishOnly>
      <Outlet />
    </EnglishOnly>
  );
}
