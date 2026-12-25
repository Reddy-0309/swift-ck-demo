import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";
import { money, paise } from "@/lib/format";

const CLIENT = { ...ORG, id: "bank", name: "Bank", kind: "client" };
const swift = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, CLIENT],
});
const buyer: Record<string, Handler> = {
  "GET /api/me": () => [200, { ...ME, capabilities: ["quote.accept", "order.place"], is_swift: false, org: CLIENT, working_in: null }],
  "GET /api/org": () => [200, CLIENT],
};
const ORDER: Schemas["OrderOut"] = {
  id: "o1", reference: "PO/7", ordered_on: "2030-01-02", amount: 2_550_002, state: "placed", has_file: false, placed_by: "Asha",
  checked_at: null, reason: "", may_check: true, row_version: 1,
};
const QUOTE: Schemas["QuotationOut"] = {
  id: "q1", code: "BANK-Q0001", title: "Forklift course", scope: "One course.", total: 2_550_003, state: "sent", valid_until: "2030-02-01", expired: false,
  order_state: null, lines: [{ text: "Storyboard", quantity: "2.5", unit: "day", price: 1_000_001, amount: 2_500_003 }],
  milestones: [{ title: "Delivery", percent: 100, amount: 2_550_003 }], payment_days: 30, warranty_days: 90, amc_rate: 1850, amc_hours: 10, amc_amount: 471_751,
  sent_at: "2030-01-01T00:00:00Z", sha256: "ab".repeat(32), decided_by_name: "", decided_at: null, reason: "", orders: [], may_decide: true, may_order: false, row_version: 2,
};

it("keeps money exact", () => {
  expect(money(123_456_789)).toBe("₹12,34,567.89");
  expect(paise("10000.01")).toBe(1_000_001);
  expect(paise("1.15")).toBe(115);
});

it("writes a quotation in paise and hundredths", async () => {
  const sent: unknown[] = [];
  serve({
    ...swift("quote.manage"),
    "GET /api/quotations": () => [200, []],
    "POST /api/quotations": async (r) => {
      sent.push(await r.json());
      return [422, problem("steps_not_100")];
    },
  });
  const user = open("/quotations");
  await user.click(await screen.findByRole("button", { name: "New quotation" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(/^Title/), "Course");
  await user.type(dialog.getByLabelText(/What is included/), "Everything");
  await user.type(dialog.getByLabelText(/^Item 1/), "Design");
  await user.clear(dialog.getByLabelText(/Quantity of item 1/));
  await user.type(dialog.getByLabelText(/Quantity of item 1/), "2.5");
  await user.type(dialog.getByLabelText(/Price for one, item 1/), "10000.01");
  await user.type(dialog.getByLabelText(/Payment 1 is due after/), "Start");
  await user.type(dialog.getByLabelText(/Share of payment 1/), "60");
  expect(dialog.getByRole("status")).toHaveTextContent("₹25,000.03. Payments add up to 60%");
  await user.type(dialog.getByLabelText(/Days to pay/), "30");
  await user.type(dialog.getByLabelText(/Warranty/), "90");
  await user.type(dialog.getByLabelText(/Yearly maintenance/), "18.5");
  await user.clear(dialog.getByLabelText(/Hours of small changes/));
  await user.type(dialog.getByLabelText(/Hours of small changes/), "10");
  await user.click(dialog.getByRole("button", { name: "Save changes" }));
  expect(await dialog.findByText("The payments must add up to 100%.")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({
    lines: [{ text: "Design", quantity: "2.5", unit: "piece", price: 1_000_001 }], milestones: [{ title: "Start", percent: 60 }],
    payment_days: 30, warranty_days: 90, amc_rate: 1850, amc_hours: 10,
  });
});

it("answers the offer on the screen, and asks for a reason to decline", async () => {
  const sent: unknown[] = [];
  serve({
    ...buyer,
    "GET /api/quotations/q1": () => [200, QUOTE],
    "POST /api/quotations/q1/decide": async (r) => {
      sent.push(await r.json());
      return sent.length === 1 ? [422, problem("reason_needed")] : [204, null];
    },
  });
  const user = open("/quotations/q1");
  expect(await screen.findByText("18.5% of the total: ₹4,717.51 a year. Hours of small changes included: 10.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Withdraw" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Decline" }));
  expect(await screen.findByText("Give a reason.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Accept" }));
  await waitFor(() => expect(sent[1]).toEqual({ sha256: QUOTE.sha256, accept: true, reason: "" }));
});

it("lets the client place an order without a file", async () => {
  const sent: unknown[] = [];
  serve({
    ...buyer,
    "GET /api/quotations/q1": () => [200, { ...QUOTE, state: "accepted", may_decide: false, may_order: true, decided_by_name: "Asha", decided_at: "2030-01-02T00:00:00Z" }],
    "POST /api/quotations/q1/orders": async (r) => {
      sent.push(await r.json());
      return [201, { id: "o1" }];
    },
  });
  const user = open("/quotations/q1");
  await user.type(await screen.findByLabelText(/Your order number/), "PO/7");
  await user.type(screen.getByLabelText(/Date of the order/), "2030-01-02");
  await user.type(screen.getByLabelText(/Amount without GST/), "25500.03");
  await user.click(screen.getByRole("button", { name: "Place the purchase order" }));
  await waitFor(() => expect(sent).toEqual([{ reference: "PO/7", ordered_on: "2030-01-02", amount: 2_550_003, upload_id: null }]));
});

it("shows finance the difference, and offers only to send it back", async () => {
  const sent: unknown[] = [];
  serve({
    ...swift("order.verify"),
    "GET /api/quotations/q1": () => [200, { ...QUOTE, state: "accepted", may_decide: false, order_state: "placed", orders: [ORDER] }],
    "POST /api/orders/o1/check": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/quotations/q1");
  expect(await screen.findByText(/differs from the quotation by ₹0.01/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "The order is right" })).not.toBeInTheDocument();
  await user.type(screen.getByLabelText(/^Reason/), "One paisa short");
  await user.click(screen.getByRole("button", { name: "Send back" }));
  await waitFor(() => expect(sent).toEqual([{ verified: false, reason: "One paisa short", row_version: 1 }]));
});

it("lets sales change a draft but only withdraw or copy what was sent", async () => {
  let state: "draft" | "sent" = "draft";
  serve({
    ...swift("quote.manage"),
    "GET /api/quotations/q1": () => [200, state === "draft" ? { ...QUOTE, state, code: null, sha256: null, may_decide: false } : { ...QUOTE, may_decide: false }],
    "POST /api/quotations/q1/send": () => {
      state = "sent";
      return [204, null];
    },
  });
  const user = open("/quotations/q1");
  expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Send to the client" }));
  expect(await screen.findByRole("heading", { name: "BANK-Q0001" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Withdraw" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copy to a new draft" })).toBeInTheDocument();
});
