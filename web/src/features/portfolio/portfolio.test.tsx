import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, serve, type Handler } from "@/app/testing";

const swift = (...capabilities: string[]): Record<string, Handler> => ({ "GET /api/me": () => [200, { ...ME, capabilities }] });
const CLIENT = {
  tenant_id: "retail", name: "Suvarna Stores", active: true, synthetic: true, guides_live: 12, courses_live: 3, reviews_waiting: 2,
  finished_percent: 64, overdue_percent: null, projects_active: 1, deliverables_late: 0, complaints_open: 2, complaints_late: 1, privacy_open: 0, privacy_late: 0,
};
const line = (meter: string, more: object) => ({ meter, unit: "x", quantity: 0, included: null, extra: 0, level: 0, row_version: 0, ...more });
const USAGE = {
  format: "swift-usage-1", month: "2026-12", first_day: "2026-12-01", last_day: "2026-12-31", preliminary: true, made_at: "2026-12-24T00:00:00Z",
  clients: [
    {
      tenant_id: "retail",
      name: "Suvarna Stores",
      lines: [
        line("seats", { quantity: 57, included: 50, extra: 7, level: 100, row_version: 3 }),
        line("video_minutes", { quantity: 850, included: 1000, level: 80, row_version: 1 }),
        line("languages", { quantity: 3 }),
        line("retainer_hours", { quantity: 4, included: 10, row_version: null }),
      ],
    },
  ],
};

it("shows each client on one line, and says why a figure is missing", async () => {
  serve({ ...swift("portfolio.view"), "GET /api/portfolio": () => [200, [CLIENT]] });
  open("/portfolio");
  expect(await screen.findByText("64%")).toBeInTheDocument();
  expect(screen.getByText("Fewer than 5 people")).toBeInTheDocument();
  expect(screen.getByText("1 late")).toBeInTheDocument();
});

it("shows what is above the plan, and lets an administrator change a limit", async () => {
  const sent = vi.fn();
  serve({
    ...swift("usage.view", "org.manage"),
    "GET /api/portfolio/usage": () => [200, USAGE],
    "PUT /api/portfolio/limits": async (r) => {
      sent(await r.json());
      return [204, null];
    },
  });
  const user = open("/usage");
  expect(await screen.findByText("7 above the plan")).toBeInTheDocument();
  expect(screen.getByText("80% or more used")).toBeInTheDocument();
  expect(screen.getByText("No limit set")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Change Retainer/ })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /^Change Seats/ }));
  const dialog = within(screen.getByRole("dialog"));
  await user.clear(dialog.getByLabelText("Included each month"));
  await user.type(dialog.getByLabelText("Included each month"), "60");
  await user.click(dialog.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sent).toHaveBeenCalledWith({ client: "retail", meter: "seats", included: 60, row_version: 3 });
});

it("keeps limits away from people who may only look", async () => {
  serve({ ...swift("usage.view"), "GET /api/portfolio/usage": () => [200, USAGE] });
  open("/usage");
  expect(await screen.findByText("7 above the plan")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Change/ })).not.toBeInTheDocument();
});
