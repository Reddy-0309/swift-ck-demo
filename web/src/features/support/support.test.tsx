import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const inClient = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, { ...ORG, id: "bank", name: "Bank", kind: "client" }],
});
const CONTRACT: Schemas["ContractOut"] = {
  id: "c1", order_id: "o1", quotation: "BANK-Q0001", title: "Forklift course", reference: "PO/7", warranty_days: 90, delivered_on: "2030-01-01",
  warranty_until: "2030-04-01", cover: "warranty", covered_until: "2030-04-01", years: [], offered: true, row_version: 3,
  next_year: { number: 1, starts_on: "2030-04-02", ends_on: "2031-04-01", amount: 471_751, hours: 10 },
};
const TICKET: Schemas["StaffTicket"] = {
  id: "t1", code: "BANK-T0001", title: "Video stops", kind: "fault", asked_kind: "fault", state: "new", cover: null, raised_on: "2030-01-03", work: "Forklift course",
  body: "It stops after ten seconds.", hours: 0, raised_by: "Lead", entries: [], change: null, may_reply: true, hours_left: null, row_version: 1,
};
const CLIENT_TICKET: Schemas["ClientTicket"] = {
  id: "t1", code: "BANK-T0001", title: "Video stops", kind: "fault", asked_kind: "fault", state: "new", cover: null, raised_on: "2030-01-03", work: "Forklift course",
  body: "It stops after ten seconds.", hours: 0, raised_by: "Lead", entries: [], change: null, may_reply: true,
};

const support = (contract: Partial<Schemas["ContractOut"]> = {}, ...capabilities: string[]): Record<string, Handler> => ({
  ...inClient(...capabilities),
  "GET /api/support/contracts": () => [200, [{ ...CONTRACT, ...contract }]],
  "GET /api/support/tickets": () => [200, [TICKET]],
});

it("orders exactly the year that the client looked at", async () => {
  const sent: unknown[] = [];
  serve({
    ...support({}, "ticket.raise", "order.place"),
    "POST /api/support/contracts/c1/years": async (r) => {
      sent.push(await r.json());
      return [201, { id: "y1" }];
    },
  });
  const user = open("/support");
  await user.click(await screen.findByRole("button", { name: "Order a year of maintenance: Forklift course" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("₹4,717.51")).toBeInTheDocument();
  expect(dialog.getByText(/This is a binding order/)).toBeInTheDocument();
  await user.click(dialog.getByRole("button", { name: "Order this year" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sent).toEqual([{ number: 1, starts_on: "2030-04-02", amount: 471_751 }]);
  expect(screen.queryByRole("button", { name: /delivery/ })).not.toBeInTheDocument();
});

it("offers only a danger for work without cover, and says why", async () => {
  const sent: unknown[] = [];
  serve({
    ...support({ cover: null }, "ticket.raise"),
    "POST /api/support/tickets": async (r) => {
      sent.push(await r.json());
      return [201, { id: "t1" }];
    },
    "GET /api/client/tickets/t1": () => [200, CLIENT_TICKET],
  });
  const user = open("/support");
  expect(await screen.findByText(/New tickets wait until another year is ordered/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "New ticket" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText(/only a danger can be reported/)).toBeInTheDocument();
  expect(within(dialog.getByLabelText(/What is it/)).getAllByRole("option")).toHaveLength(1);
  await user.type(dialog.getByLabelText(/^Title/), "Wrong valve");
  await user.type(dialog.getByLabelText(/What happened/), "Step 2 names the wrong valve");
  await user.click(dialog.getByRole("button", { name: "Send the ticket" }));
  expect(await screen.findByRole("heading", { name: "Video stops" })).toBeInTheDocument();
  expect(sent).toEqual([{ kind: "danger", title: "Wrong valve", body: "Step 2 names the wrong valve", contract_id: "c1" }]);
});

it("lets the project manager record the delivery", async () => {
  const sent: unknown[] = [];
  const none = { id: null, delivered_on: null, warranty_until: null, cover: null, covered_until: null, next_year: null, row_version: 0 };
  serve({
    ...support(none, "ticket.manage"),
    "POST /api/support/contracts": async (r) => {
      sent.push(await r.json());
      return sent.length === 1 ? [422, problem("date_ahead")] : [201, { id: "c1" }];
    },
  });
  const user = open("/support");
  await user.click(await screen.findByRole("button", { name: "Record the delivery: Forklift course" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(/Delivered on/), "2030-01-01");
  await user.click(dialog.getByRole("button", { name: "Save changes" }));
  expect(await dialog.findByText("This date is in the future.")).toBeInTheDocument();
  await user.click(dialog.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sent[1]).toEqual({ order_id: "o1", delivered_on: "2030-01-01" });
});

it("compares a ticket with the plan before anything else", async () => {
  const sent: unknown[] = [];
  let now = { ...TICKET, hours_left: 4 as number | null };
  serve({
    ...inClient("ticket.manage", "project.manage"),
    "GET /api/support/tickets/t1": () => [200, now],
    "GET /api/support/projects": () => [200, [{ id: "p1", title: "Safety" }]],
    "POST /api/support/tickets/t1/check": async (r) => {
      sent.push(await r.json());
      now = { ...now, kind: "change", cover: "outside", state: "open", hours: 6, row_version: 2 };
      return [204, null];
    },
    "POST /api/support/tickets/t1/change": async (r) => {
      sent.push(await r.json());
      now = { ...now, state: "moved", may_reply: false, row_version: 3, change: { code: "BANK-C0001", project_id: "p1", state: "estimated" } };
      return [204, null];
    },
  });
  const user = open("/support/tickets/t1");
  const compare = await screen.findByRole("button", { name: "Compare with the plan" });
  expect(screen.queryByRole("button", { name: "Solve" })).not.toBeInTheDocument();
  await user.click(compare);
  let dialog = within(screen.getByRole("dialog"));
  await user.selectOptions(dialog.getByLabelText(/What is it/), "change");
  expect(dialog.getByText(/Hours of changes left in this year: 4/)).toBeInTheDocument();
  await user.type(dialog.getByLabelText(/Estimated hours/), "6");
  await user.click(dialog.getByRole("button", { name: "Compare with the plan" }));
  expect(await screen.findByText("Outside the plan")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Ask the client" }));
  dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByLabelText(/Billable hours/)).toHaveValue(6);
  await user.click(dialog.getByRole("button", { name: "Ask the client" }));
  expect(await screen.findByRole("link", { name: "Change request BANK-C0001" })).toHaveAttribute("href", "/projects/p1");
  expect(sent).toEqual([
    { kind: "change", hours: 6, row_version: 1 },
    { project_id: "p1", hours: 6, days: 0, note: "", row_version: 2 },
  ]);
  expect(screen.queryByRole("button", { name: "Compare with the plan" })).not.toBeInTheDocument();
});

it("sends a note as a note, and a message as a message", async () => {
  const sent: unknown[] = [];
  serve({
    ...inClient("ticket.manage"),
    "GET /api/support/tickets/t1": () => [200, TICKET],
    "POST /api/support/tickets/t1/replies": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/support/tickets/t1");
  await user.type(await screen.findByLabelText(/Your message/), "Hello");
  await user.click(screen.getByLabelText(/The client has to answer/));
  await user.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  await user.click(screen.getByLabelText(/Only for Swift/));
  expect(screen.queryByLabelText(/The client has to answer/)).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent).toEqual([
    { text: "Hello", note: false, waiting: true },
    { text: "Hello", note: true, waiting: false },
  ]);
});

it("shows the client a closed ticket without a form", async () => {
  const entries: Schemas["ClientTicket"]["entries"] = [{ id: "e1", kind: "checked", text: "warranty", by: null, at: "2030-01-04T10:00:00Z" }];
  serve({ ...inClient("ticket.raise"), "GET /api/client/tickets/t1": () => [200, { ...CLIENT_TICKET, state: "solved", cover: "warranty", may_reply: false, entries }] });
  open("/support/tickets/t1");
  expect(await screen.findByText(/This ticket is closed/)).toBeInTheDocument();
  expect(screen.getAllByText("Included in the warranty")).toHaveLength(2);
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});
