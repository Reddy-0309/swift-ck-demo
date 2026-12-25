import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const CLIENT = { ...ORG, id: "bank", name: "Bank", kind: "client" };
const home = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities }],
  "GET /api/org": () => [200, ORG],
});
const inside = (more: object, ...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank", ...more }],
  "GET /api/org": () => [200, CLIENT],
});
const ENQUIRY: Schemas["EnquiryOut"] = {
  id: "e1", number: 1, company: "Acme Tiles", contact_name: "Asha Rao", contact_email: "asha@acme.example", contact_phone: "", need: "Safety training",
  source: "referral", state: "open", owner: "Devika", client_id: null, note: "", lost_reason: null, may_decide: false, created_at: "2030-01-01T00:00:00Z", row_version: 1,
} as unknown as Schemas["EnquiryOut"];
const NDA: Schemas["NdaOut"] = {
  id: "n1", number: 3, template_number: 2, legal_name: "Bank Ltd", title: "Confidentiality", body: "We keep secrets.", sha256: "ab".repeat(32), state: "sent",
  created_at: "2030-01-01T00:00:00Z", signed_at: null, signatures: [], may_sign: true, row_version: 1,
} as unknown as Schemas["NdaOut"];

it("proposes a client, and tells why the code was refused", async () => {
  const sent: unknown[] = [];
  serve({
    ...home("enquiry.manage"),
    "GET /api/enquiries": () => [200, [ENQUIRY]],
    "POST /api/enquiries/e1/propose": async (r) => {
      sent.push(await r.json());
      return sent.length === 1 ? [409, problem("org_taken")] : [204, null];
    },
  });
  const user = open("/enquiries");
  await user.click(await screen.findByRole("button", { name: "Propose as client: Acme Tiles" }));
  const dialog = screen.getByRole("dialog");
  await user.type(within(dialog).getByLabelText(/Client code/), "acme");
  await user.click(within(dialog).getByRole("button", { name: "Propose as client" }));
  expect(await within(dialog).findByText("That client code is already in use.")).toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Propose as client" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sent[1]).toEqual({ code: "acme", row_version: 1 });
});

it("offers the decision only to somebody who may take it", async () => {
  const sent: unknown[] = [];
  serve({
    ...home("org.manage"),
    "GET /api/enquiries": () => [
      200,
      [
        { ...ENQUIRY, state: "proposed", client_id: "acme", may_decide: true },
        { ...ENQUIRY, id: "e2", company: "Own proposal", state: "proposed", client_id: "own" },
      ],
    ],
    "POST /api/enquiries/e1/decide": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/enquiries");
  await user.click(await screen.findByRole("button", { name: "Decide: Acme Tiles" }));
  expect(screen.queryByRole("button", { name: "Decide: Own proposal" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "New enquiry" })).not.toBeInTheDocument();
  await user.type(screen.getByLabelText(/Why it goes back/), "Which plant?");
  await user.click(screen.getByRole("button", { name: "Send back" }));
  await waitFor(() => expect(sent).toEqual([{ agree: false, note: "Which plant?", row_version: 1 }]));
});

it("signs exactly the text on the screen, after a password when the service asks", async () => {
  const sent: unknown[] = [];
  let confirmed = false;
  serve({
    ...inside({ is_swift: false, org: CLIENT, working_in: null }, "nda.sign"),
    "GET /api/ndas/n1": () => [200, NDA],
    "POST /api/me/reauth": () => {
      confirmed = true;
      return [204, null];
    },
    "POST /api/ndas/n1/sign": async (r) => {
      sent.push(await r.json());
      return confirmed ? [204, null] : [403, problem("reauthentication_required")];
    },
  });
  const user = open("/agreements/n1");
  expect(await screen.findByText("We keep secrets.")).toBeInTheDocument();
  await user.type(screen.getByLabelText(/Your position/), "Director");
  await user.click(screen.getByLabelText(/I have read the text/));
  await user.click(screen.getByRole("button", { name: "Sign the agreement" }));
  const dialog = await screen.findByRole("dialog");
  await user.type(within(dialog).getByLabelText(/Password/), "pw");
  await user.type(within(dialog).getByLabelText(/code/i), "123456");
  await user.click(within(dialog).getByRole("button", { name: "Continue" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]).toEqual({ sha256: NDA.sha256, job_title: "Director", agree: true });
});

it("sends somebody without an authenticator to their account first", async () => {
  serve({
    ...inside({ mfa_enrolled: false, mfa_due_at: "2030-01-15T00:00:00Z" }, "nda.sign"),
    "GET /api/ndas/n1": () => [200, NDA],
  });
  open("/agreements/n1");
  expect(await screen.findByText(/Signing needs an authenticator app/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Sign the agreement" })).not.toBeInTheDocument();
  expect(screen.getByText(/From 15 Jan 2030 you cannot sign in without one/)).toBeInTheDocument();
});

it("shows the text before it is sent", async () => {
  const seen = serve({
    ...inside({}, "nda.manage"),
    "GET /api/ndas": () => [200, []],
    "POST /api/ndas/preview": () => [200, { title: "Confidentiality", body: "Filled in for Bank Ltd." }],
    "POST /api/ndas": () => [201, { id: "n1" }],
    "GET /api/ndas/n1": () => [200, { ...NDA, may_sign: false }],
  });
  const user = open("/agreements");
  await user.click(await screen.findByRole("button", { name: "New agreement" }));
  await user.type(screen.getByLabelText(/Registered address/), "1 Hill Road");
  await user.click(screen.getByRole("button", { name: "Show the text" }));
  expect(await screen.findByText("Filled in for Bank Ltd.")).toBeInTheDocument();
  expect(seen.some((r) => r.method === "POST" && new URL(r.url).pathname === "/api/ndas")).toBe(false);
  await user.click(screen.getByRole("button", { name: "Send for signature" }));
  expect(await screen.findByRole("heading", { name: "Agreement 3" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Cancel agreement" })).toBeInTheDocument();
});
