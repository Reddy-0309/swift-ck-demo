import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "retail", name: "Retail", kind: "client" };
const desk: Record<string, Handler> = {
  "GET /api/me": () => [200, { ...ME, org: CLIENT, is_swift: false, capabilities: ["privacy.request"] }],
  "GET /api/org": () => [200, CLIENT],
};
const publicPage: Record<string, Handler> = {
  "GET /api/portal-at": () => [200, { org: null, portal: null }],
  "GET /api/complaints/officer": () => [200, { name: "Meera" }],
};
const at = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString();
const ROW = {
  id: "g1", number: 7, topic: "access", state: "received", received_at: at(-60), acknowledge_by: at(12.5), acknowledged_at: null,
  acknowledge_missed_at: null, resolve_by: at(660.5), resolved_at: null, resolve_missed_at: null, outcome: null, own: false,
};

it("takes a complaint without an account and shows the code once", async () => {
  let sent: unknown;
  serve({
    ...publicPage,
    "POST /api/complaints": async (r) => {
      sent = await r.json();
      return [201, { code: "ABCD-EFGH-JKLM-NPQR", acknowledge_by: at(72), resolve_by: at(720) }];
    },
  });
  const user = open("/complaint");
  expect(await screen.findByText("Responsible: Meera")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("What is it about?"), "My personal data");
  await user.type(screen.getByLabelText("What happened?"), "Delete my number");
  await user.click(screen.getByRole("button", { name: "Send the complaint" }));
  expect(await screen.findByText("ABCD-EFGH-JKLM-NPQR")).toBeInTheDocument();
  expect(sent).toEqual({ org: "", topic: "privacy", text: "Delete my number", name: "", email: null, language: "en" });
});

it("explains a code that matches nothing", async () => {
  serve({ ...publicPage, "POST /api/complaints/status": () => [404, { code: "unknown_code", message: "x" }] });
  const user = open("/complaint");
  await user.type(await screen.findByLabelText("Your code"), "AAAA-BBBB-CCCC-DDDD");
  await user.click(screen.getByRole("button", { name: "Open" }));
  expect(await screen.findByText(/Nothing matches this code/)).toBeInTheDocument();
});

it("shows how long is left, what is late and what was done late", async () => {
  serve({
    ...desk,
    "GET /api/grievances/officer": () => [200, { name: "", email: "", row_version: 0 }],
    "GET /api/grievances": () => [
      200,
      [
        ROW,
        { ...ROW, id: "g2", number: 8, acknowledge_missed_at: at(-1) },
        { ...ROW, id: "g3", number: 9, state: "resolved", acknowledged_at: at(-2), resolved_at: at(-1), resolve_missed_at: at(-3), outcome: "upheld" },
      ],
    ],
  });
  open("/grievances");
  expect(await screen.findByText("12 hours left")).toBeInTheDocument();
  expect(screen.getAllByText("27 days left")).toHaveLength(2);
  expect(screen.getByText("Late, not done")).toBeInTheDocument();
  expect(screen.getByText("Done late")).toBeInTheDocument();
});

it("answers a complaint, but not the reader's own", async () => {
  const sent = vi.fn();
  let own = false;
  const detail = { ...ROW, name: "Ravi", email: null, language: "hi", text: "Too small", has_account: true, entries: [] };
  serve({
    ...desk,
    "GET /api/grievances/g1": () => [200, { ...detail, own }],
    "POST /api/grievances/g1/answer": async (r) => {
      sent(await r.json());
      own = true;
      return [204, null];
    },
  });
  const user = open("/grievances/g1");
  const form = within((await screen.findByRole("button", { name: "Send the answer" })).closest("form") as HTMLElement);
  await user.type(form.getByLabelText(/Your answer/), "Which phone?");
  await user.click(form.getByLabelText(/I need something/));
  await user.click(form.getByRole("button"));
  await waitFor(() => expect(sent).toHaveBeenCalledWith({ text: "Which phone?", waiting: true }));
  expect(await screen.findByText(/somebody else answers it/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send the answer" })).not.toBeInTheDocument();
});
