import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const CLIENT = { ...ORG, id: "bank", name: "Bank", kind: "client" };
const inClient = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, CLIENT],
});
const office = (...capabilities: string[]): Record<string, Handler> => ({ "GET /api/me": () => [200, { ...ME, capabilities }] });

const BANK = { holder: "Swift", name: "Test Bank", account: "123456789", ifsc: "TEST0000001" };
const PAPER = {
  description: "Course: Delivery", quotation: "BANK-Q0001", order_reference: "PO/7",
  seller: { legal_name: "Swift", address: "1 Road", gstin: "29AAGCB7383J1Z4", state: "29", bank: BANK, signatory: "A" },
  buyer: { legal_name: "Bank Ltd", address: "2 Road", gstin: null, state: "29" },
  seller_state: "Karnataka", place_of_supply: "Karnataka", sac: "998314", rate: 1800, taxable: 100_000, cgst: 9000, sgst: 9000, state_tax: "SGST", igst: 0,
  total: 118_000, period_start: null, period_end: null,
};
const LISTED: Schemas["InvoiceListed"] = {
  id: "i1", code: "SSP/26-27/00001", description: "Course: Delivery", issued_on: "2030-01-02", due_on: "2030-02-01", total: 118_000, outstanding: 118_000,
  status: "overdue", days_late: 12,
};
const PAID: Schemas["PaymentOut"] = { id: "p1", received_on: "2030-01-05", amount: 50_000, tds: 1000, reference: "UTR 1", void_reason: "", row_version: 1 };
const INVOICE: Schemas["InvoiceOut"] = {
  ...PAPER, ...LISTED, credit_code: null, credited_on: null, credit_reason: "", has_file: true, has_credit_file: false, payments: [], may_change: true, row_version: 4,
};
const OPEN: Schemas["ToInvoice"] = {
  missing: [],
  orders: [
    {
      quotation: "BANK-Q0001", title: "Course", reference: "PO/7",
      open: [
        { order_id: "o1", kind: "milestone", step: 1, title: "Delivery", amount: 100_000, period_start: null },
        { order_id: "o1", kind: "amc", step: 1, title: "", amount: 15_000, period_start: null },
      ],
    },
  ],
};
const finance = (found = OPEN): Record<string, Handler> => ({
  ...inClient("invoice.manage"),
  "GET /api/invoices": () => [200, [LISTED]],
  "GET /api/invoices/open": () => [200, found],
  "GET /api/billing/profile": () => [200, null],
  "GET /api/billing/states": () => [200, [{ code: "29", name: "Karnataka" }]],
  "GET /api/invoices/i1": () => [200, INVOICE],
});

it("issues exactly what finance looked at", async () => {
  const sent: unknown[] = [];
  serve({
    ...finance(),
    "POST /api/invoices/preview": async (r) => {
      sent.push(await r.json());
      return [200, { ...PAPER, payment_days: 30, fingerprint: "f".repeat(64) }];
    },
    "POST /api/invoices": async (r) => {
      sent.push(await r.json());
      return [201, { id: "i1" }];
    },
  });
  const user = open("/invoices");
  await user.click(await screen.findByRole("button", { name: "Prepare the invoice for Delivery" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByText("CGST at 9%")).toBeInTheDocument();
  expect(dialog.getByText("SGST at 9%")).toBeInTheDocument();
  expect(dialog.getByText("₹1,180.00")).toBeInTheDocument();
  await user.click(dialog.getByRole("button", { name: "Issue the invoice" }));
  expect(await screen.findByRole("heading", { name: "SSP/26-27/00001" })).toBeInTheDocument();
  const ask = { order_id: "o1", kind: "milestone", step: 1, period_start: null };
  expect(sent).toEqual([ask, { ...ask, fingerprint: "f".repeat(64) }]);
});

it("asks when the first year of maintenance starts", async () => {
  const preview = vi.fn();
  serve({
    ...finance(),
    "POST /api/invoices/preview": async (r) => {
      preview(await r.json());
      return [409, problem("already_invoiced")];
    },
  });
  const user = open("/invoices");
  await user.click(await screen.findByRole("button", { name: "Prepare the invoice for Maintenance, year 1" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(preview).not.toHaveBeenCalled();
  await user.type(dialog.getByLabelText(/First day of the first year/), "2030-04-01");
  await user.click(dialog.getByRole("button", { name: "Show the invoice" }));
  expect(await dialog.findByText(/This has an invoice already/)).toBeInTheDocument();
  expect(preview).toHaveBeenCalledWith({ order_id: "o1", kind: "amc", step: 1, period_start: "2030-04-01" });
  expect(dialog.queryByRole("button", { name: "Issue the invoice" })).not.toBeInTheDocument();
});

it("says what is missing before an invoice can be prepared", async () => {
  serve(finance({ ...OPEN, missing: ["settings_missing", "profile_missing"] }));
  open("/invoices");
  expect(await screen.findByText(/Swift's billing settings are not approved yet/)).toBeInTheDocument();
  expect(screen.getByText("Fill in the billing details of this client first.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Prepare/ })).not.toBeInTheDocument();
});

it("records a payment and the tax kept back in paise", async () => {
  const pay = vi.fn();
  serve({
    ...finance(),
    "POST /api/invoices/i1/payments": async (r) => {
      pay(await r.json());
      return [409, problem("too_much")];
    },
  });
  const user = open("/invoices/i1");
  await user.type(await screen.findByLabelText(/Received on/), "2030-01-05");
  await user.type(screen.getByLabelText(/Amount received/), "500.10");
  await user.type(screen.getByLabelText(/TDS kept back/), "10");
  await user.click(screen.getByRole("button", { name: "Record the payment" }));
  expect(await screen.findByText(/more than what is still to pay/)).toBeInTheDocument();
  expect(pay).toHaveBeenCalledWith({ received_on: "2030-01-05", amount: 50_010, tds: 1000, reference: "" });
});

it("strikes out a payment, with a reason", async () => {
  const strike = vi.fn();
  serve({
    ...finance(),
    "GET /api/invoices/i1": () => [200, { ...INVOICE, payments: [PAID, { ...PAID, id: "p2", void_reason: "Bounced" }] }],
    "POST /api/payments/p1/void": async (r) => {
      strike(await r.json());
      return [204, null];
    },
  });
  const user = open("/invoices/i1");
  expect(await screen.findByText("Struck out: Bounced")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Strike out the payment of ₹500.00" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.type(dialog.getByLabelText(/Reason/), "Typed wrong");
  await user.click(dialog.getByRole("button", { name: "Strike out" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(strike).toHaveBeenCalledWith({ reason: "Typed wrong", row_version: 1 });
});

it("shows a client their paper, and nothing to change", async () => {
  serve({
    ...inClient("invoice.view"),
    "GET /api/invoices/i1": () => [200, { ...INVOICE, may_change: false, has_file: false, buyer: { ...PAPER.buyer, state: "27" }, igst: 18_000, cgst: 0, sgst: 0 }],
  });
  open("/invoices/i1");
  expect(await screen.findByText("IGST at 18%")).toBeInTheDocument();
  expect(screen.getByText("Days late: 12")).toBeInTheDocument();
  expect(screen.getByText(/The PDF is being made/)).toBeInTheDocument();
  for (const name of ["Record the payment", "Cancel with a credit note", "Download the invoice"]) {
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  }
});

const DATA: Schemas["SettingsIn"] = {
  legal_name: "Swift", address: "1 Road", gstin: "29AAGCB7383J1Z4", prefix: "SSP", work_sac: "998314", work_rate: 1800, amc_sac: "998319", amc_rate: 1250,
  bank: BANK, signatory: "A",
};
const VERSION: Schemas["SettingsOut"] = {
  id: "s2", number: 2, data: DATA, author: "Fin", approved_by: null, approved_at: null, may_approve: true, row_version: 3,
};

it("lets a second person approve the bank account", async () => {
  const approve = vi.fn();
  serve({
    ...office("billing.approve"),
    "GET /api/billing/settings": () => [200, { current: null, waiting: VERSION }],
    "POST /api/billing/settings/approve": async (r) => {
      approve(await r.json());
      return [403, problem("own_settings")];
    },
  });
  const user = open("/billing");
  expect(await screen.findByText("123456789")).toBeInTheDocument();
  expect(screen.getByText("SAC 998319, GST 12.5%")).toBeInTheDocument();
  expect(screen.queryByText("What clients still owe")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Approve these settings" }));
  expect(await screen.findByText("Somebody else has to approve what you wrote.")).toBeInTheDocument();
  expect(approve).toHaveBeenCalledWith({ row_version: 3 });
});

it("starts a new version from the one in use, and shows who owes what", async () => {
  const write = vi.fn();
  const sums = { not_due: 100, to_30: 0, to_60: 0, to_90: 0, over_90: 118_000, total: 118_100 };
  serve({
    ...office("invoice.manage"),
    "GET /api/billing/settings": () => [200, { current: { ...VERSION, approved_by: "Adm", approved_at: "2030-01-01T00:00:00Z", may_approve: false }, waiting: null }],
    "GET /api/billing/ageing": () => [200, { on: "2030-03-01", clients: [{ client: "bank", name: "Bank", ...sums }], sum: sums }],
    "PUT /api/billing/settings": async (r) => {
      write(await r.json());
      return [204, null];
    },
  });
  const user = open("/billing");
  expect(await screen.findByRole("cell", { name: "All clients" })).toBeInTheDocument();
  expect(screen.getAllByText("₹1,180.00")).toHaveLength(2);
  await user.click(await screen.findByRole("button", { name: "Write new settings" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.clear(dialog.getByLabelText(/GST rate for Project work/));
  await user.type(dialog.getByLabelText(/GST rate for Project work/), "12.5");
  await user.click(dialog.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(write).toHaveBeenCalledWith({ ...DATA, work_rate: 1250, row_version: 0 });
});
