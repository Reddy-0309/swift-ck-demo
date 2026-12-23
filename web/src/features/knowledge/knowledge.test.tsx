import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "bank", name: "Kaveri Bank", kind: "client" };
const session: Record<string, Handler> = {
  "GET /api/me": () => [200, { ...ME, capabilities: ["knowledge.read", "draft.edit"], working_in: "bank" }],
  "GET /api/org": () => [200, CLIENT],
};
const block = (key: string, text: string) => ({
  key, type: "step", text, origin: "written", page: null, span_start: null, span_end: null, confidence: null,
  doubt: null, uncited_reason: "Agreed with the client", differs: [],
});
const VERSION = {
  id: "v1", guide_id: "g1", guide_key: "sop-1.pump", number: 1, title: "Start the pump", language: "en", risk: "LOW",
  state: "draft", minor: false, row_version: 1, escalation_route: null, source_id: null, source_label: null,
  newer_source_id: null, source_changed: false, content_hash: null, next_role: null, effective_from: null, effective_to: null,
  stop_reason: null, blocks: [block("a", "Open valve V-7."), block("b", "Press start.")], problems: [], not_minor: ["first_version"],
  translations: [], decisions: [], comments: [], actions: ["edit", "submit"],
  audience: [], task_ids: [], situation_codes: [], equipment_models: [], asset_ids: [], zone_ids: [], workflow_states: [], screen_ids: [],
};

it("returns to the open client after a reload, and keeps both edits when two people save one draft", async () => {
  const theirs = { ...VERSION, row_version: 2, blocks: [block("a", "Open valve V-7 slowly."), block("b", "Press start twice.")] };
  const saves: { row_version: number; blocks: { text: string }[] }[] = [];
  let changed = false;
  serve({
    ...session,
    "GET /api/versions/v1": () => [200, changed ? theirs : VERSION],
    "GET /api/guides/g1": () => [404, problem("not_found")],
    "PUT /api/versions/v1": async (r) => {
      const body = (await r.json()) as (typeof saves)[number];
      saves.push(body);
      changed = true;
      return body.row_version === 1 ? [409, problem("stale")] : [200, { ...theirs, row_version: 3 }];
    },
  });
  const user = open("/versions/v1");
  const first = await screen.findByLabelText("Text of block 1");
  expect(screen.getByText("Kaveri Bank")).toBeInTheDocument();
  await user.clear(first);
  await user.type(first, "Open valve V-7 fully.");
  await user.click(screen.getByRole("button", { name: "Save changes" }));

  const dialog = await screen.findByRole("dialog", { name: "Someone else saved this draft" });
  expect(within(dialog).getByText("Open valve V-7 slowly.")).toBeInTheDocument();
  expect(within(dialog).queryByText("Press start twice.")).not.toBeInTheDocument();
  const go = within(dialog).getByRole("button", { name: "Continue with this" });
  expect(go).toBeDisabled();
  await user.click(within(dialog).getByRole("radio", { name: /Yours/ }));
  await user.click(go);
  await waitFor(() => expect(saves).toHaveLength(2));
  expect(saves[1]?.row_version).toBe(2);
  expect(saves[1]?.blocks.map((b) => b.text)).toEqual(["Open valve V-7 fully.", "Press start twice."]);
});

it("shows a plain message when a screen breaks, not the technical one", async () => {
  const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
  serve({ ...session, "GET /api/versions/v1": () => [200, { id: "v1" }], "GET /api/guides/g1": () => [404, problem("not_found")] });
  open("/versions/v1");
  expect(await screen.findByRole("heading", { name: /Something went wrong/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to the start page" })).toHaveAttribute("href", "/");
  expect(screen.queryByText(/undefined/)).not.toBeInTheDocument();
  quiet.mockRestore();
});

it("shows an Arabic translation from right to left with codes kept whole, and marks sample text", async () => {
  const text = "افتح الصمام V-7 ببطء.";
  serve({
    ...session,
    "GET /api/translations/t1": () => [200, {
      id: "t1", language: "ar", revision: 1, state: "draft", origin: "sample", title: "تشغيل المضخة", escalation_route: null,
      source_escalation_route: null, row_version: 1, content_hash: null, stop_reason: null,
      version: { id: "v1", number: 1, title: "Start the pump", language: "en", risk: "LOW", state: "draft" },
      blocks: [{ key: "a", type: "step", source: "Open valve V-7 slowly.", text }],
      problems: [{ code: "values_changed", block_key: "a", missing: ["V-7"], added: [] }],
      decisions: [], comments: [], actions: ["edit", "submit"],
    }],
  });
  open("/translations/t1");
  const field = await screen.findByLabelText("Block 1 in العربية");
  expect(field).toHaveAttribute("dir", "rtl");
  expect(field).toHaveAttribute("lang", "ar");
  expect(field).toHaveAccessibleDescription(/Missing: V-7/);
  const code = screen.getAllByText("V-7").find((e) => e.tagName === "BDI");
  expect(code?.closest('[dir="rtl"]')).not.toBeNull();
  expect(screen.getByText("Needs native review")).toBeInTheDocument();
  expect(screen.getByText(/Nobody who speaks/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Submit for review" })).toBeDisabled();
});
