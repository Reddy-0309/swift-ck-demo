import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "bank", name: "Bank", kind: "client" };
const base: Record<string, Handler> = {
  "GET /api/me": () => [200, { ...ME, capabilities: ["host.manage", "package.export"], working_in: "bank" }],
  "GET /api/org": () => [200, CLIENT],
};
const HOST = {
  id: "h1", name: "Counter desk", status: "active", work_roles: ["teller"], created_at: "2026-01-01T00:00:00Z", last_used_at: null, row_version: 3,
};

it("asks for the password when a new key needs it, sends the change again and shows the secrets once", async () => {
  let confirmed = false;
  const bodies: unknown[] = [];
  serve({
    ...base,
    "GET /api/hosts": () => [200, []],
    "POST /api/hosts": async (r) => {
      bodies.push(await r.json());
      return confirmed ? [201, { host: HOST, api_key: "sck_host_bank.k.s", claim_secret: "claim-secret" }] : [403, problem("reauthentication_required")];
    },
    "POST /api/me/reauth": () => {
      confirmed = true;
      return [204, null];
    },
  });
  const user = open("/hosts");
  await user.click(await screen.findByRole("button", { name: "Add application" }));
  const form = screen.getByRole("dialog", { name: "Add application" });
  await user.type(within(form).getByLabelText("Name"), "Counter desk");
  await user.type(within(form).getByLabelText("Job roles it may claim"), "teller, manager,, teller");
  await user.click(within(form).getByRole("button", { name: "Add application" }));
  const confirm = await screen.findByRole("dialog", { name: "Confirm it is you" });
  await user.type(within(confirm).getByLabelText("Password"), "secret");
  await user.type(within(confirm).getByLabelText("Code"), "123456");
  await user.click(within(confirm).getByRole("button", { name: "Continue" }));

  const shown = await screen.findByRole("dialog", { name: "Keys for Counter desk" });
  expect(within(shown).getByText("sck_host_bank.k.s")).toBeInTheDocument();
  expect(bodies).toEqual([1, 2].map(() => ({ name: "Counter desk", work_roles: ["teller", "manager"] })));
  await user.click(within(shown).getByRole("button", { name: "Close" }));
  expect(screen.queryByText("sck_host_bank.k.s")).not.toBeInTheDocument();
});

it("offers no download for a package that must not be used", async () => {
  const row = {
    package_id: "p1", name: "Basics", status: "withdrawn_content", expires_at: "2030-01-01T00:00:00Z", expired: false, key_revoked: false,
    usable: false, languages: ["en"], guides: 2, size: 9, sha256: "x", key_id: "k", issued_at: "2026-01-01T00:00:00Z",
  };
  serve({ ...base, "GET /api/packages": () => [200, [row, { ...row, package_id: "p2", name: "Good", status: "current", usable: true }]] });
  open("/packages");
  expect(await screen.findByText("Has withdrawn content")).toBeInTheDocument();
  expect(screen.getByText("Must not be used")).toBeInTheDocument();
  await waitFor(() => expect(screen.getAllByRole("button", { name: /^Download/ })).toHaveLength(1));
  expect(screen.getByRole("button", { name: "Download: Good" })).toBeInTheDocument();
});
