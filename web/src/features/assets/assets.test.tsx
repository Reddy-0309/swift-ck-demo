import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve } from "@/app/testing";
import type { Schemas } from "@/lib/api";

it("lists what an ending licence affects, the most urgent first", async () => {
  const use = (kind: "course" | "guide", title: string) => ({ kind, id: title, title, live: true, declared: [], asset_id: null });
  const rows: Schemas["RightsUse"][] = [
    { rights_id: "r1", kind: "own_work", title: "Own icons", holder: "Swift", expires_at: null, state: "valid", uses: [] },
    { rights_id: "r2", kind: "licence", title: "Stock photo", holder: "Agency", expires_at: "2030-01-20T00:00:00Z", state: "expired", uses: [use("course", "Safe pickup"), use("guide", "Spill")] },
  ];
  serve({
    "GET /api/me": () => [200, { ...ME, capabilities: ["rights.manage", "course.manage"], working_in: "bank" }],
    "GET /api/org": () => [200, { ...ORG, id: "bank", name: "Bank", kind: "client" }],
    "GET /api/rights-uses": () => [200, rows],
  });
  open("/assets?view=uses");
  expect(await screen.findByRole("link", { name: "Safe pickup" })).toHaveAttribute("href", "/courses/Safe pickup");
  expect(screen.getByText("Spill")).toBeInTheDocument();
  expect(screen.getByText(/^Expired/)).toBeInTheDocument();
  expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)[0]).toMatch(/^Stock photo/);
});
