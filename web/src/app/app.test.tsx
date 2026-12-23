import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { expect, it, vi } from "vitest";
import type { Language } from "@/lib/i18n";
import { Providers } from "./Providers";
import { routes } from "./routes";

type Handler = (request: Request) => [number, unknown] | Promise<[number, unknown]>;

const ORG = {
  id: "swift", kind: "swift", name: "Swift", region: "ap-south-1", timezone: "Asia/Kolkata", default_language: "en",
  active: true, brand_colour: "#1F4E79", mfa_roles: [], single_session: false, synthetic: true,
  available_roles: ["admin", "sme"], row_version: 1,
};
const ME = {
  id: "u1", display_name: "Priya", login_id: "priya", language: "en", roles: ["admin"], is_swift: true,
  capabilities: ["user.manage", "org.manage", "audit.view"], mfa_enrolled: true, mfa_required: true, org: ORG,
};
const TOKEN = { access_token: "secret-access-token", expires_in: 900, recovery_codes: [] };
const problem = (code: string, message = code) => ({ code, message, correlation_id: "ref-12345", fields: [] });

/** A stand-in for the service, keyed by "METHOD /path". Returns the requests it received. */
function serve(handlers: Record<string, Handler>): Request[] {
  const seen: Request[] = [];
  const defaults: Record<string, Handler> = {
    "POST /api/auth/refresh": () => [200, TOKEN],
    "GET /api/me": () => [200, ME],
  };
  vi.stubGlobal("fetch", async (input: RequestInfo, init?: RequestInit) => {
    const request = new Request(typeof input === "string" ? `https://app.test${input}` : input, init);
    seen.push(request.clone());
    const name = `${request.method} ${new URL(request.url).pathname}`;
    const handler = handlers[name] ?? defaults[name];
    const [status, body] = handler ? await handler(request) : [404, problem("not_found", `No handler for ${name}`)];
    return new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });
  });
  return seen;
}

function open(path: string, language: Language = "en") {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers language={language}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return userEvent.setup();
}

const signedOut: Handler = () => [401, problem("unauthenticated")];

it("signs in with a second step and keeps the token out of storage and the page", async () => {
  const seen = serve({
    "POST /api/auth/refresh": signedOut,
    "POST /api/auth/login": () => [200, { step: "mfa", challenge: "ch", token: null }],
    "POST /api/auth/mfa/verify": () => [200, TOKEN],
  });
  const user = open("/");
  await user.type(await screen.findByLabelText("Organisation code"), "swift");
  await user.type(screen.getByLabelText("Sign-in name or employee number"), "priya");
  await user.type(screen.getByLabelText("Password"), "a-long-password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await user.type(await screen.findByLabelText("Code"), "123456");
  await user.click(screen.getByRole("button", { name: "Continue" }));
  expect(await screen.findByRole("heading", { name: "Welcome, Priya" })).toHaveFocus();
  expect(seen.at(-1)?.headers.get("authorization")).toBe("Bearer secret-access-token");
  expect(globalThis.localStorage).toHaveLength(0);
  expect(sessionStorage).toHaveLength(0);
  expect(document.cookie).toBe("");
  expect(document.body.innerHTML).not.toContain("secret-access-token");
});

it("explains a refused sign-in in the chosen language", async () => {
  serve({
    "POST /api/auth/refresh": signedOut,
    "POST /api/auth/login": () => [401, problem("invalid_credentials")],
  });
  const user = open("/");
  await user.click(await screen.findByRole("button", { name: "ಕನ್ನಡ" }));
  expect(document.documentElement).toHaveAttribute("lang", "kn");
  await user.type(screen.getByLabelText("ಸಂಸ್ಥೆಯ ಕೋಡ್"), "bank");
  await user.type(screen.getByLabelText("ಸೈನ್-ಇನ್ ಹೆಸರು ಅಥವಾ ಉದ್ಯೋಗಿ ಸಂಖ್ಯೆ"), "x");
  await user.type(screen.getByLabelText("ಪಾಸ್‌ವರ್ಡ್"), "x");
  await user.click(screen.getByRole("button", { name: "ಸೈನ್ ಇನ್ ಮಾಡಿ" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("ವಿವರಗಳು ಸರಿಯಾಗಿಲ್ಲ");
});

it("turns the page around for Arabic", async () => {
  serve({ "POST /api/auth/refresh": signedOut });
  open("/", "ar");
  await screen.findByRole("heading", { name: "تسجيل الدخول" });
  expect(document.documentElement).toHaveAttribute("dir", "rtl");
});

it("refreshes once when several requests find the token expired", async () => {
  let refreshes = 0;
  let expired = false;
  const list: Handler = () => (expired ? [401, problem("unauthenticated")] : [200, { items: [], total: 0 }]);
  serve({
    "POST /api/auth/refresh": () => {
      refreshes += 1;
      expired = false;
      return [200, TOKEN];
    },
    "GET /api/users": list,
  });
  const user = open("/people");
  await screen.findByText(/Nobody matches/);
  expect(refreshes).toBe(1);
  expired = true;
  await user.selectOptions(screen.getByLabelText("Status"), "active");
  await waitFor(() => expect(refreshes).toBe(2));
  expect(await screen.findByText(/Nobody matches/)).toBeVisible();
});

it("returns to sign-in when the session was ended elsewhere", async () => {
  let live = true;
  serve({
    "POST /api/auth/refresh": () => (live ? [200, TOKEN] : [401, problem("session_ended")]),
    "GET /api/users": () => (live ? [200, { items: [], total: 0 }] : [401, problem("session_ended")]),
  });
  const user = open("/people");
  await screen.findByText(/Nobody matches/);
  live = false;
  await user.selectOptions(screen.getByLabelText("Status"), "active");
  expect(await screen.findByText("Your session has ended. Sign in again.")).toBeVisible();
});

it("does not sign people out when the network drops", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  open("/");
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  expect(screen.queryByLabelText("Password")).toBeNull();
});

it("hides what a person may not do, also at its address", async () => {
  serve({ "GET /api/me": () => [200, { ...ME, capabilities: ["knowledge.query"], is_swift: false }] });
  open("/people");
  expect(await screen.findByRole("heading", { name: "This page does not exist" })).toBeVisible();
  expect(screen.queryByRole("link", { name: "People" })).toBeNull();
});

it("names the client in every request and offers a way back after another tab moved", async () => {
  const client = { ...ORG, id: "bank", kind: "client", name: "Kaveri Bank" };
  let moved = false;
  const seen = serve({
    "GET /api/orgs": () => [200, [{ id: "bank", name: "Kaveri Bank", region: "ap-south-1", active: true, assigned: true }]],
    "POST /api/orgs/bank/enter": () => {
      moved = false;
      return [200, { id: "bank", name: "Kaveri Bank" }];
    },
    "GET /api/org": () => [200, client],
    "GET /api/users": () => (moved ? [409, problem("organisation_changed")] : [200, { items: [], total: 0 }]),
  });
  const user = open("/clients");
  await user.click(await screen.findByRole("button", { name: "Open Kaveri Bank" }));
  expect(await screen.findByText("Working in a client")).toBeVisible();
  await user.click(screen.getByRole("link", { name: "People" }));
  await screen.findByText(/Nobody matches/);
  expect(seen.at(-1)?.headers.get("x-org")).toBe("bank");
  expect(seen.filter((r) => r.url.endsWith("/api/me")).every((r) => !r.headers.has("x-org") && !r.headers.has("x-home"))).toBe(true);

  moved = true;
  await user.selectOptions(screen.getByLabelText("Status"), "active");
  await user.click(await screen.findByRole("button", { name: "Open Kaveri Bank again here" }));
  await waitFor(() => expect(screen.queryByText(/Another tab opened/)).toBeNull());
});

it("shows a one-time code once and does not offer approval roles to a client administrator", async () => {
  const org = { ...ORG, id: "bank", kind: "client", available_roles: ["hazard_reviewer", "worker"] };
  const seen = serve({
    "GET /api/me": () => [200, { ...ME, capabilities: ["user.manage"], is_swift: false, org }],
    "GET /api/users": () => [200, { items: [], total: 0 }],
    "POST /api/users": () => [201, { user: { ...ME, display_name: "Ravi", is_minor: false }, one_time_code: "ABCD-EFGH-JKLM" }],
  });
  const user = open("/people");
  await user.click(await screen.findByRole("button", { name: "Add person" }));
  const dialog = within(screen.getByRole("dialog", { name: "Add person" }));
  expect(dialog.getByRole("checkbox", { name: "Hazard reviewer" })).toBeDisabled();
  await user.type(dialog.getByLabelText("Name"), "Ravi");
  await user.type(dialog.getByLabelText("Sign-in name"), "E-7");
  await user.click(dialog.getByRole("button", { name: "Add person" }));
  expect(await screen.findByText("ABCD-EFGH-JKLM")).toBeVisible();
  const sent = seen.find((r) => r.method === "POST" && r.url.endsWith("/api/users"));
  expect(await sent?.json()).toMatchObject({ login_id: "E-7", roles: ["worker"], email: null });
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("ABCD-EFGH-JKLM")).toBeNull();
});

it("shows the reference when the service fails", async () => {
  serve({ "GET /api/audit": () => [500, problem("internal")] });
  open("/audit");
  const alert = await screen.findByRole("alert", undefined, { timeout: 8000 });
  expect(alert).toHaveTextContent("ref-12345");
}, 10_000);

it("ignores a second click while busy, and keeps focus on the button", async () => {
  let finish: () => void = () => undefined;
  const seen = serve({
    "GET /api/audit": () => [200, { items: [], next_before: null }],
    "GET /api/audit/verify": () =>
      new Promise((resolve) => {
        finish = () => resolve([200, { ok: true, entries: 3, problem: null }]);
      }),
  });
  const user = open("/audit");
  const check = await screen.findByRole("button", { name: "Check the chain" });
  await user.click(check);
  await user.click(check);
  expect(check).toHaveFocus();
  finish();
  expect(await screen.findByText("The chain is complete: 3 entries.")).toBeVisible();
  expect(seen.filter((r) => r.url.endsWith("/verify"))).toHaveLength(1);
});
