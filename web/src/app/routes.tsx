import type { ReactNode } from "react";
import { Link, Navigate, Outlet, type RouteObject } from "react-router";
import { ErrorNotice, Loading, Page } from "@/design/ui";
import { Account } from "@/features/account/Account";
import { Activate } from "@/features/auth/Activate";
import { Forgot } from "@/features/auth/Forgot";
import { SignIn } from "@/features/auth/SignIn";
import { Home } from "@/features/Home";
import { useI18n } from "@/lib/i18n";
import { useMe, useSession } from "./session";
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

export const routes: RouteObject[] = [
  {
    element: <SignedOut />,
    children: [
      { path: "/activate", element: <Activate /> },
      { path: "/forgot", element: <Forgot /> },
    ],
  },
  {
    element: <SignedIn />,
    children: [
      { path: "/", element: <Home /> },
      { path: "/account", element: <Account /> },
      {
        element: <AdminArea />,
        children: [
          { path: "/clients", lazy: () => import("@/features/admin/Clients") },
          { path: "/design", lazy: () => import("@/features/design/Gallery") },
          {
            element: <Can any={["user.manage"]} />,
            children: [{ path: "/people", lazy: () => import("@/features/admin/People") }],
          },
          {
            element: <Can any={["audit.view"]} />,
            children: [{ path: "/audit", lazy: () => import("@/features/admin/Audit") }],
          },
          {
            element: <Can any={["org.manage", "branding.manage"]} />,
            children: [{ path: "/settings", lazy: () => import("@/features/admin/Settings") }],
          },
        ],
      },
      { path: "*", element: <NotFound /> },
    ],
  },
];
