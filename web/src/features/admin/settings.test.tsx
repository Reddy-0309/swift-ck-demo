import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve } from "@/app/testing";

const ADMIN = {
  ...ME, org: { ...ORG, id: "acme", kind: "client", name: "Acme" }, is_swift: false, roles: ["client_admin"],
  capabilities: ["branding.manage", "sso.manage", "enrolment.manage"],
};
const LOOK = {
  known: true, name: "Acme", default_language: "en", brand_colour: "#14532D", accent_colour: "#14532D", logo_url: null, words: {}, sso: false,
  logo_upload_id: null, sender_name: "", sender_address: "no-reply@app.test", portal_url: null, row_version: 0,
};
const DIRECTORY = {
  sso: { issuer: "https://id.test", client_id: "app", has_secret: true, domains: ["acme.test"], create_accounts: false, enabled: true, row_version: 3 },
  redirect_uris: ["https://app.test/api/sso/callback"], scim_url: "https://app.test/api/scim/v2", scim_since: null, scim_last_used: null,
};
const me = (): [number, unknown] => [200, ADMIN];

it("does not accept a colour that white text cannot stand on", async () => {
  const seen = serve({ "GET /api/me": me, "GET /api/branding": () => [200, LOOK], "PUT /api/branding": () => [200, { ...LOOK, row_version: 1 }] });
  const user = open("/settings");
  const accent = await screen.findByLabelText("Second colour");
  await user.type(accent, "#FFD700");
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: /^Use #/ }));
  await user.type(screen.getByLabelText("Heading"), "Acme Academy");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(seen.some((r) => r.method === "PUT")).toBe(true));
  const body = (await seen.find((r) => r.method === "PUT")?.json()) as Record<string, unknown>;
  expect(body).toMatchObject({ brand_colour: "#14532D", row_version: 0, words: { en: { heading: "Acme Academy" } } });
  expect(body["accent_colour"]).not.toBe("#FFD700");
});

it("keeps the stored client secret unless somebody types a new one", async () => {
  const seen = serve({ "GET /api/me": me, "GET /api/connections": () => [200, DIRECTORY], "PUT /api/connections/sso": () => [204, null] });
  const user = open("/settings?view=directory");
  expect(await screen.findByLabelText("Client secret")).toHaveValue("");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(seen.some((r) => r.method === "PUT")).toBe(true));
  expect(await seen.find((r) => r.method === "PUT")?.json()).toMatchObject({ client_secret: null, domains: ["acme.test"], row_version: 3 });
});

it("shows the directory key once", async () => {
  serve({ "GET /api/me": me, "GET /api/connections": () => [200, DIRECTORY], "POST /api/connections/scim-token": () => [201, { token: "scim_abc" }] });
  const user = open("/settings?view=directory");
  await user.click(await screen.findByRole("button", { name: "Make a key" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("scim_abc")).toBeVisible();
  await user.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(screen.queryByText("scim_abc")).toBeNull();
});

it("sends somebody without a password to their organisation to confirm a change", async () => {
  serve({
    "GET /api/me": () => [200, { ...ADMIN, has_password: false }],
    "GET /api/connections": () => [200, DIRECTORY],
    "POST /api/connections/scim-token": () => [403, problem("reauthentication_required")],
  });
  const user = open("/settings?view=directory");
  await user.click(await screen.findByRole("button", { name: "Make a key" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByRole("button", { name: "Use my organisation account" })).toBeEnabled();
  expect(dialog.queryByLabelText("Password")).toBeNull();
});

it("says what became of each message and sends one again", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const at = "2027-01-01T00:00:00Z";
  const hook = {
    id: "h1", name: "HR", url: "https://hr.test/in", events: ["course.completed"], enabled: true, row_version: 1,
    recent: [
      { id: "d1", event: "course.completed", created_at: at, attempts: 8, status: 500, problem: null, delivered_at: null, gave_up_at: at },
      { id: "d2", event: "ping", created_at: at, attempts: 1, status: 200, problem: null, delivered_at: at, gave_up_at: null },
    ],
  };
  const seen = serve({ "GET /api/me": me, "GET /api/webhooks": () => [200, [hook]], "POST /api/webhook-deliveries/d1/again": () => [204, null] });
  const user = open("/settings?view=webhooks");
  expect(await screen.findByText("Given up after 8 tries")).toBeVisible();
  expect(screen.getByText("Delivered")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Send again" }));
  await waitFor(() => expect(seen.some((r) => r.url.endsWith("/again"))).toBe(true));
});

it("shows the settings of the other systems only to people who may change them", async () => {
  serve({ "GET /api/me": () => [200, { ...ADMIN, capabilities: ["branding.manage"] }], "GET /api/branding": () => [200, LOOK] });
  open("/settings?view=lti");
  expect(await screen.findByLabelText("Brand colour")).toBeVisible();
  expect(screen.queryByRole("link", { name: "Learning systems" })).toBeNull();
});
