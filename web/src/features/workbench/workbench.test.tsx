import { screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const base: Record<string, Handler> = {
  "GET /api/me": () => [200, { ...ME, capabilities: ["storyboard.edit", "course.manage"], working_in: "bank" }],
  "GET /api/org": () => [200, { ...ORG, id: "bank", name: "Bank", kind: "client" }],
  "GET /api/sources/s1": () => [200, { id: "s1", title: "Deck", pages: 1, findings: [] }],
};
const item = (id: string, more: Partial<Schemas["ItemOut"]>): Schemas["ItemOut"] => ({
  id, kind: "objective", module_id: null, state: "proposed", origin: "drafted", content: { text: `Objective ${id}` }, page: 1, excerpt: "Count the till.", span_start: 0,
  span_end: 15, decided_by: null, row_version: 1, ...more,
});
const conversion = {
  id: "k1", title: "Deck", language: "en", source_id: "s1", deliverable_id: null, status: "ready", reason: null, model: null, warnings: [], exported: [], items: 2, undecided: 2,
  created_at: "2030-01-01T00:00:00Z", row_version: 1,
  entries: [item("a", {}), item("b", { excerpt: null, page: null, span_start: null, span_end: null, origin: "written" })],
};

it("accepts only what has a passage, and exports only when all is decided", async () => {
  let now = conversion;
  const states: unknown[] = [];
  serve({
    ...base,
    "GET /api/conversions/k1": () => [200, now],
    "PUT /api/conversion-items/a/state": async (r) => {
      states.push(await r.json());
      now = { ...conversion, undecided: 0, entries: conversion.entries.map((x) => ({ ...x, state: "accepted" as const })) };
      return [204, null];
    },
  });
  const user = open("/workbench/k1");
  expect(await screen.findByRole("button", { name: "Accept: Objective b" })).toBeDisabled();
  expect(screen.getByText("No passage yet. Choose one before you accept it.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Make drafts" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Accept: Objective a" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Make drafts" })).toBeEnabled());
  expect(states).toEqual([{ state: "accepted", row_version: 1 }]);
});

it("says that the worker is still reading a large deck", async () => {
  serve({ ...base, "GET /api/conversions/k1": () => [200, { ...conversion, status: "queued", items: 0, undecided: 0, entries: [] }] });
  open("/workbench/k1");
  expect(await screen.findByText("The document is being read. You can leave this page.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Make drafts" })).not.toBeInTheDocument();
});
