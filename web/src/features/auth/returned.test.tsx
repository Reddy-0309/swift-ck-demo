import { screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ME, open, ORG, PORTAL, problem, serve, TOKEN } from "@/app/testing";

const out = (): [number, unknown] => [401, problem("unauthenticated")];
const LEARNER = { ...ME, org: { ...ORG, id: "acme", kind: "client", name: "Acme" }, is_swift: false, roles: ["worker"], capabilities: ["course.learn"] };
const ACME = {
  ...PORTAL, name: "Acme", brand_colour: "#14532D", accent_colour: "#7C2D12", sso: true,
  words: { en: { heading: "Acme Academy", welcome: "Learn here.", help: "" }, hi: { heading: "एक्मे अकादमी", welcome: "", help: "" } },
};
const css = (name: string) => document.documentElement.style.getPropertyValue(name);
afterEach(() => vi.restoreAllMocks());

it("asks for no code and shows the client's look at the client's own address", async () => {
  const seen = serve({
    "POST /api/auth/refresh": out,
    "GET /api/portal-at": () => [200, { org: "acme", portal: ACME }],
    "POST /api/auth/login": () => [401, problem("invalid_credentials")],
  });
  const user = open("/");
  expect(await screen.findByText("Acme Academy")).toBeVisible();
  expect(screen.queryByLabelText("Organisation code")).toBeNull();
  expect([css("--brand"), css("--accent")]).toEqual(["#14532D", "#7C2D12"]);
  await user.click(screen.getByRole("button", { name: "हिन्दी" }));
  expect(await screen.findByText("एक्मे अकादमी")).toBeVisible();
  // Nobody wrote a Hindi welcome, so the default language stands in and says so.
  expect(screen.getByText("Learn here.").closest("[lang]")).toHaveAttribute("lang", "en");
  await user.click(screen.getByRole("button", { name: "English" }));
  await user.type(screen.getByLabelText(/^Sign-in name/), "w.asha");
  await user.type(screen.getByLabelText("Password"), "x");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await waitFor(() => expect(seen.some((r) => r.url.endsWith("/login"))).toBe(true));
  expect(await seen.find((r) => r.url.endsWith("/login"))?.json()).toMatchObject({ org: "acme" });
});

it("knows the client on the pages for a first or a forgotten password too", async () => {
  const seen = serve({
    "POST /api/auth/refresh": out,
    "GET /api/portal-at": () => [200, { org: "acme", portal: ACME }],
    "POST /api/auth/forgot": () => [204, null],
  });
  const user = open("/forgot");
  // No field that vanishes again: the form waits until the address is known.
  expect(screen.queryByLabelText(/Organisation code/)).toBeNull();
  await user.type(await screen.findByLabelText(/^Sign-in name/), "w.asha");
  expect(screen.queryByLabelText(/Organisation code/)).toBeNull();
  await user.click(screen.getByRole("button", { name: "Send code" }));
  await waitFor(() => expect(seen.some((r) => r.url.endsWith("/forgot"))).toBe(true));
  expect(await seen.find((r) => r.url.endsWith("/forgot"))?.json()).toMatchObject({ org: "acme", login: "w.asha" });
});

it("never lets branding touch the safety colours", async () => {
  const set = vi.spyOn(CSSStyleDeclaration.prototype, "setProperty");
  serve({ "POST /api/auth/refresh": out, "GET /api/portal-at": () => [200, { org: "acme", portal: ACME }] });
  open("/");
  await screen.findByText("Acme Academy");
  const names = new Set(set.mock.calls.map(([name]) => name).filter((n) => n.startsWith("--")));
  expect([...names].sort()).toEqual(["--accent", "--brand"]);
});

it("offers the organisation's own sign-in once the code names one that has it", async () => {
  serve({ "POST /api/auth/refresh": out, "GET /api/portal/acme": () => [200, ACME], "GET /api/portal/other": () => [200, { ...PORTAL, name: "Other" }] });
  const user = open("/");
  const code = await screen.findByLabelText(/Organisation code/);
  await user.type(code, "other");
  expect(await screen.findByText("Other")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Use my organisation account" })).toBeNull();
  await user.clear(code);
  await user.type(code, "acme");
  expect(await screen.findByRole("button", { name: "Use my organisation account" })).toBeEnabled();
});

it("opens the session once when somebody comes back from their organisation", async () => {
  let inside = false;
  const seen = serve({
    "POST /api/auth/refresh": () => (inside ? [200, TOKEN] : out()),
    "GET /api/me": () => [200, LEARNER],
    "GET /api/learn": () => [200, { mine: [], catalogue: [] }],
    "POST /api/sso/finish": () => {
      inside = true;
      return [200, { step: "done", challenge: null, token: TOKEN }];
    },
  });
  open("/sso?result=sign_in");
  expect(await screen.findByText("Acme")).toBeVisible();
  expect(seen.filter((r) => r.url.endsWith("/api/sso/finish"))).toHaveLength(1);
});

it("still asks for the second step after the provider", async () => {
  serve({ "POST /api/auth/refresh": out, "POST /api/sso/finish": () => [200, { step: "mfa", challenge: "c", token: null }] });
  open("/sso?result=sign_in");
  expect(await screen.findByLabelText("Code")).toBeVisible();
});

it("explains why the provider's answer was not accepted, and signs nobody in", async () => {
  const seen = serve({ "POST /api/auth/refresh": out });
  open("/sso?problem=domain_not_allowed");
  expect(await screen.findByText(/does not belong to this organisation/)).toBeVisible();
  expect(seen.some((r) => r.url.endsWith("/finish"))).toBe(false);
});

it("takes a launch straight to its course, and names the problem when it fails", async () => {
  const seen = serve({
    "POST /api/auth/refresh": out,
    "GET /api/me": () => [200, LEARNER],
    "POST /api/lti/finish": () => [200, { course_id: "c1", sign_in: { step: "done", challenge: null, token: TOKEN } }],
  });
  open("/lti");
  await waitFor(() => expect(seen.some((r) => r.url.endsWith("/api/learn/courses/c1"))).toBe(true));
  open("/lti?problem=launch_expired");
  expect(await screen.findByText("launch_expired")).toBeVisible();
});
