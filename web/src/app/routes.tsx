import type { ReactNode } from "react";
import { Link, Navigate, Outlet, type RouteObject } from "react-router";
import { ErrorNotice, Loading, Page } from "@/design/ui";
import { Account } from "@/features/account/Account";
import { Activate } from "@/features/auth/Activate";
import { Forgot } from "@/features/auth/Forgot";
import { LtiReturn, SsoReturn } from "@/features/auth/Returned";
import { SignIn } from "@/features/auth/SignIn";
import { Home } from "@/features/Home";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { useMe, useSession } from "./session";
import { OfflineApp } from "@/features/field/Offline";
import { AdminArea, Shell } from "./Shell";

function Waiting({ children }: { children: ReactNode }) {
  return <main className="mx-auto max-w-lg px-4 py-10">{children}</main>;
}

/** Signed-out people see the sign-in screen at the address they asked for, then continue there. */
function SignedIn() {
  const { state } = useSession();
  if (state.status === "loading") return <Waiting><Loading /></Waiting>;
  if (state.status === "error") {
    return (
      <Waiting>
        <ErrorNotice error={state.error} onRetry={() => location.reload()} />
      </Waiting>
    );
  }
  if (state.status === "offline") return <OfflineApp />;
  return state.status === "out" ? <SignIn ended={state.ended} /> : <Shell />;
}

function SignedOut() {
  const { state } = useSession();
  return state.status === "in" ? <Navigate to="/" replace /> : <Outlet />;
}

function Can({ any }: { any: string[] }) {
  const { can } = useMe();
  return any.some(can) ? <Outlet /> : <NotFound />;
}

/** Screens about one client. Swift people first open the client these belong to. */
function InClient({ any, title }: { any: string[]; title: Key }) {
  const { t } = useI18n();
  const { me, can, away } = useMe();
  if (!any.some(can)) return <NotFound />;
  if (away || !me.is_swift) return <Outlet />;
  return (
    <Page title={t(title)}>
      <p>{t("studio.openClient")}</p>
      <p>
        <Link to="/clients">{t("orgs.title")}</Link>
      </p>
    </Page>
  );
}

function NotFound() {
  const { t } = useI18n();
  return (
    <Page title={t("app.notFound")}>
      <p>
        <Link to="/">{t("app.goHome")}</Link>
      </p>
    </Page>
  );
}

/** A fault in a screen. The person gets a way on, never the technical text. */
function Broken() {
  const { t } = useI18n();
  return (
    <Waiting>
      <Page title={t("error.internal")}>
        <p>
          <a href="/" className="btn">
            {t("app.goHome")}
          </a>
        </p>
      </Page>
    </Waiting>
  );
}

export const routes: RouteObject[] = [
  { path: "/verify/:code", errorElement: <Broken />, hydrateFallbackElement: <Loading />, lazy: () => import("@/features/public/Verify") },
  { path: "/complaint", errorElement: <Broken />, hydrateFallbackElement: <Loading />, lazy: () => import("@/features/grievance/PublicComplaint") },
  // Outside the two groups: somebody can be signed in already when they come back.
  { path: "/sso", element: <SsoReturn />, errorElement: <Broken /> },
  { path: "/lti", element: <LtiReturn />, errorElement: <Broken /> },
  {
    element: <SignedOut />,
    errorElement: <Broken />,
    children: [
      { path: "/activate", element: <Activate /> },
      { path: "/forgot", element: <Forgot /> },
    ],
  },
  {
    element: <SignedIn />,
    errorElement: <Broken />,
    hydrateFallbackElement: <Loading />,
    children: [
      { path: "/", element: <Home /> },
      { path: "/account", element: <Account /> },
      { path: "/learn", lazy: () => import("@/features/learn/Learn").then((m) => ({ Component: m.LearnHome })) },
      { path: "/learn/:courseId", lazy: () => import("@/features/learn/Learn").then((m) => ({ Component: m.CoursePage })) },
      { path: "/learn/:courseId/:stepId", lazy: () => import("@/features/learn/StepPage") },
      { path: "/learn/certificates/:certificateId", lazy: () => import("@/features/learn/Certificate") },
      { path: "/practice", lazy: () => import("@/features/practice/Practice").then((m) => ({ Component: m.PracticeHome })) },
      { path: "/practice/:attemptId", lazy: () => import("@/features/practice/Practice").then((m) => ({ Component: m.AttemptPage })) },
      { path: "/check-in/:sessionId", lazy: () => import("@/features/learn/CheckIn") },
      {
        element: <InClient any={["knowledge.query"]} title="field.title" />,
        children: [
          {
            path: "/field",
            lazy: () => import("@/features/field/Field").then((m) => ({ Component: m.FieldLayout })),
            children: [
              { index: true, lazy: () => import("@/features/field/Field").then((m) => ({ Component: m.FieldHome })) },
              { path: ":key", lazy: () => import("@/features/field/Field").then((m) => ({ Component: m.FieldGuide })) },
            ],
          },
        ],
      },
      {
        element: <AdminArea />,
        children: [
          { path: "/clients", lazy: () => import("@/features/admin/Clients") },
          {
            element: <Can any={["enquiry.manage", "org.manage"]} />,
            children: [{ path: "/enquiries", lazy: () => import("@/features/lifecycle/Enquiries") }],
          },
          {
            element: <InClient any={["quote.manage", "quote.accept", "order.verify"]} title="nav.quotations" />,
            children: [
              { path: "/quotations", lazy: () => import("@/features/lifecycle/Quotations") },
              { path: "/quotations/:quotationId", lazy: () => import("@/features/lifecycle/QuotationPage") },
            ],
          },
          {
            element: <InClient any={["nda.manage", "nda.sign"]} title="nav.agreements" />,
            children: [
              { path: "/agreements", lazy: () => import("@/features/lifecycle/Agreements") },
              { path: "/agreements/:ndaId", lazy: () => import("@/features/lifecycle/AgreementPage") },
            ],
          },
          {
            element: <InClient any={["invoice.manage", "invoice.view"]} title="nav.invoices" />,
            children: [
              { path: "/invoices", lazy: () => import("@/features/billing/Invoices") },
              { path: "/invoices/:invoiceId", lazy: () => import("@/features/billing/InvoicePage") },
            ],
          },
          {
            element: <InClient any={["ticket.manage", "ticket.raise", "quote.manage", "invoice.manage"]} title="nav.support" />,
            children: [{ path: "/support", lazy: () => import("@/features/support/Support") }],
          },
          {
            element: <InClient any={["ticket.manage", "ticket.raise"]} title="nav.support" />,
            children: [{ path: "/support/tickets/:ticketId", lazy: () => import("@/features/support/TicketPage") }],
          },
          {
            element: <Can any={["invoice.manage", "billing.approve"]} />,
            children: [{ path: "/billing", lazy: () => import("@/features/billing/Billing") }],
          },
          { path: "/portfolio", lazy: () => import("@/features/portfolio/Portfolio") },
          { path: "/usage", lazy: () => import("@/features/portfolio/Usage") },
          { path: "/design", lazy: () => import("@/features/design/Gallery") },
          {
            element: <InClient any={["project.manage", "storyboard.edit", "qa.signoff", "media.produce"]} title="nav.tasks" />,
            children: [{ path: "/tasks", lazy: () => import("@/features/projects/Tasks") }],
          },
          {
            element: <InClient any={["project.manage", "storyboard.edit", "qa.signoff", "media.produce"]} title="nav.pastWork" />,
            children: [{ path: "/past-work", lazy: () => import("@/features/projects/PastWork") }],
          },
          {
            element: <InClient any={["project.manage", "storyboard.edit", "qa.signoff", "media.produce", "start.waive"]} title="nav.projects" />,
            children: [
              { path: "/projects", lazy: () => import("@/features/projects/Projects") },
              { path: "/projects/:projectId", lazy: () => import("@/features/projects/ProjectPage") },
            ],
          },
          {
            element: <InClient any={["project.manage", "storyboard.edit", "qa.signoff", "media.produce"]} title="nav.projects" />,
            children: [
              { path: "/projects/:projectId/items/:itemId", lazy: () => import("@/features/projects/ItemPage") },
              { path: "/projects/:projectId/items/:itemId/tests", lazy: () => import("@/features/projects/QualityPage") },
              { path: "/test-runs/:runId", lazy: () => import("@/features/projects/RunPage") },
              { path: "/defects/:defectId", lazy: () => import("@/features/projects/DefectPage") },
              { path: "/builds/:buildId", lazy: () => import("@/features/projects/BuildPage") },
              { path: "/builds/:buildId/release", lazy: () => import("@/features/projects/ReleasePage") },
              {
                element: <Can any={["project.manage"]} />,
                children: [{ path: "/projects/new/:briefId", lazy: () => import("@/features/projects/Intake") }],
              },
            ],
          },
          {
            element: <Can any={["review.comment"]} />,
            children: [
              { path: "/reviews/builds", lazy: () => import("@/features/projects/ClientReview").then((m) => ({ Component: m.ReviewList })) },
              { path: "/reviews/builds/:buildId", lazy: () => import("@/features/projects/ClientReview").then((m) => ({ Component: m.ReviewBuild })) },
              { path: "/reviews/projects/:projectId", lazy: () => import("@/features/projects/ClientReview").then((m) => ({ Component: m.ReviewProject })) },
            ],
          },
          {
            element: <InClient any={["storyboard.edit"]} title="nav.workbench" />,
            children: [
              { path: "/workbench", lazy: () => import("@/features/workbench/Conversions") },
              { path: "/workbench/:conversionId", lazy: () => import("@/features/workbench/ConversionPage") },
            ],
          },
          {
            element: <InClient any={["language.draft", "language.approve", "media.produce"]} title="nav.localisation" />,
            children: [
              { path: "/localisation", lazy: () => import("@/features/localisation/Hub") },
              { path: "/localisation/:tableId/:language", lazy: () => import("@/features/localisation/SheetPage") },
            ],
          },
          {
            element: <InClient any={["asset.manage", "rights.manage", "project.manage", "storyboard.edit", "qa.signoff"]} title="nav.assets" />,
            children: [{ path: "/assets", lazy: () => import("@/features/assets/Assets") }],
          },
          {
            element: <InClient any={["knowledge.read"]} title="nav.guides" />,
            children: [
              { path: "/reviews", lazy: () => import("@/features/knowledge/Reviews") },
              { path: "/guides", lazy: () => import("@/features/knowledge/Guides") },
              { path: "/guides/:guideId/media", lazy: () => import("@/features/knowledge/MediaPage") },
              { path: "/versions/:versionId", lazy: () => import("@/features/knowledge/VersionPage") },
              { path: "/translations/:translationId", lazy: () => import("@/features/knowledge/TranslationPage") },
              { path: "/documents", lazy: () => import("@/features/knowledge/Documents") },
              { path: "/documents/:sourceId", lazy: () => import("@/features/knowledge/DocumentPage") },
              { path: "/needs", lazy: () => import("@/features/knowledge/Needs") },
              { path: "/preview/:key", lazy: () => import("@/features/knowledge/Preview") },
              {
                element: <Can any={["rights.manage"]} />,
                children: [{ path: "/rights", lazy: () => import("@/features/knowledge/Rights") }],
              },
            ],
          },
          {
            element: <InClient any={["package.export", "package.download"]} title="nav.packages" />,
            children: [{ path: "/packages", lazy: () => import("@/features/delivery/Packages") }],
          },
          {
            element: <InClient any={["host.manage"]} title="nav.hosts" />,
            children: [{ path: "/hosts", lazy: () => import("@/features/delivery/Hosts") }],
          },
          {
            element: <InClient any={["scenario.manage", "version.review"]} title="nav.scenarios" />,
            children: [
              { path: "/scenarios", lazy: () => import("@/features/practice/Scenarios") },
              { path: "/scenarios/:scenarioId", lazy: () => import("@/features/practice/ScenarioPage") },
            ],
          },
          {
            element: <InClient any={["course.manage", "project.manage", "version.review", "analytics.view"]} title="nav.readiness" />,
            children: [{ path: "/readiness", lazy: () => import("@/features/practice/Readiness") }],
          },
          {
            element: <InClient any={["analytics.view"]} title="nav.impact" />,
            children: [
              { path: "/impact", lazy: () => import("@/features/impact/Impact") },
              { path: "/impact/:courseId", lazy: () => import("@/features/impact/CourseImpact") },
            ],
          },
          { element: <Can any={["team.view"]} />, children: [{ path: "/team", lazy: () => import("@/features/impact/Team") }] },
          {
            element: <InClient any={["course.manage"]} title="nav.courses" />,
            children: [
              { path: "/courses", lazy: () => import("@/features/courses/Courses") },
              { path: "/courses/questions/:bankId", lazy: () => import("@/features/courses/BankPage") },
              { path: "/courses/:courseId", lazy: () => import("@/features/courses/CoursePage") },
            ],
          },
          {
            element: <InClient any={["enrolment.manage"]} title="nav.enrolment" />,
            children: [
              { path: "/enrolment", lazy: () => import("@/features/courses/Enrolment") },
              { path: "/courses/:courseId/people", lazy: () => import("@/features/courses/Roster") },
            ],
          },
          {
            element: <InClient any={["session.manage", "session.run"]} title="nav.sessions" />,
            children: [
              { path: "/sessions", lazy: () => import("@/features/training/Sessions") },
              { path: "/sessions/:sessionId", lazy: () => import("@/features/training/SessionPage") },
              { path: "/sessions/:sessionId/code", lazy: () => import("@/features/training/CodePage") },
            ],
          },
          {
            element: <InClient any={["enrolment.manage", "analytics.view", "course.manage"]} title="nav.awards" />,
            children: [{ path: "/awards", lazy: () => import("@/features/awards/Awards") }],
          },
          {
            element: <InClient any={["course.manage", "assignment.grade"]} title="nav.engagement" />,
            children: [{ path: "/engagement", lazy: () => import("@/features/engagement/Engagement") }],
          },
          {
            element: <InClient any={["assignment.grade"]} title="nav.grading" />,
            children: [{ path: "/grading", lazy: () => import("@/features/courses/Grading") }],
          },
          {
            element: <Can any={["user.manage"]} />,
            children: [{ path: "/people", lazy: () => import("@/features/admin/People") }],
          },
          {
            element: <Can any={["privacy.request", "privacy.manage"]} />,
            children: [
              { path: "/privacy", lazy: () => import("@/features/privacy/Privacy") },
              { path: "/grievances", lazy: () => import("@/features/grievance/Desk").then((m) => ({ Component: m.DeskHome })) },
              { path: "/grievances/:grievanceId", lazy: () => import("@/features/grievance/Desk").then((m) => ({ Component: m.DeskDetail })) },
            ],
          },
          {
            element: <Can any={["audit.view"]} />,
            children: [{ path: "/audit", lazy: () => import("@/features/admin/Audit") }],
          },
          {
            element: <Can any={["org.manage", "branding.manage", "sso.manage"]} />,
            children: [{ path: "/settings", lazy: () => import("@/features/admin/Settings") }],
          },
        ],
      },
      { path: "*", element: <NotFound /> },
    ],
  },
];
