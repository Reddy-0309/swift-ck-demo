import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const staff = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, { ...ORG, id: "bank", name: "Bank", kind: "client" }],
});
const LISTED = {
  id: "f1", code: "BANK-D0001", title: "The button does nothing", severity: "major", state: "open", closed_as: null, build: 1, seen_build: 1,
  created_at: "2030-01-01T00:00:00Z",
} satisfies Schemas["DefectListed"];
const QUALITY = {
  project_id: "p1", project: "Parcel app", deliverable_id: "d1", deliverable: "App", newest: { id: "x2", number: 2, version: "1.1", ready: true },
  cases: [{ id: "c1", number: 1, title: "Send a report", steps: "Open it", expected: "Sent", revision: 1, row_version: 1, last: null }],
  runs: [], defects: [LISTED, { ...LISTED, id: "f2", title: "Old one", state: "closed", closed_as: "retested" }], may_write: true, run_blocked: null,
} as unknown as Schemas["QualityOut"];
const DEFECT = {
  ...LISTED, body: "Tapped it twice", build_id: "x1", project_id: "p1", deliverable_id: "d1", deliverable: "App", reported_by: "Farhan", pictures: [], entries: [], crew: [],
  steps: ["fixed", "not_a_defect"], retest_blocked: null, may_edit: true, may_plan: false, row_version: 4,
} as unknown as Schemas["DefectOut"];

it("shows what is not tested yet, and hides closed defects until asked", async () => {
  serve({ ...staff("qa.signoff"), "GET /api/deliverables/d1/quality": () => [200, QUALITY] });
  const user = open("/projects/p1/items/d1/tests");
  expect(await screen.findByText("1 of 1 still need a result on the newest build.")).toBeInTheDocument();
  expect(screen.getByText("Not tested on this build")).toBeInTheDocument();
  expect(screen.queryByText("Old one")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show closed ones (1)" }));
  expect(screen.getByText("Old one")).toBeInTheDocument();
});

it("says why somebody cannot test, and offers no run to others", async () => {
  serve({ ...staff("qa.signoff"), "GET /api/deliverables/d1/quality": () => [200, { ...QUALITY, run_blocked: "own_work" }] });
  open("/projects/p1/items/d1/tests");
  expect(await screen.findByText(/somebody else has to test it/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Start a test run" })).not.toBeInTheDocument();
});

it("asks for a defect when a case fails, and finishes only a complete run", async () => {
  const sent: unknown[] = [];
  const run = {
    id: "r1", project_id: "p1", deliverable_id: "d1", deliverable: "App", build_id: "x2", build: 2, address: "https://test.example.com", version: "1.1", device: "Phone",
    by: "Farhan", started_at: "2030-01-01T00:00:00Z", finished_at: null, superseded: false, may_edit: true, known: [LISTED],
    cases: [{ case_id: "c1", number: 1, title: "Send a report", steps: "Open it", expected: "Sent", result: null }],
  };
  serve({
    ...staff("qa.signoff"),
    "GET /api/test-runs/r1": () => [200, run],
    "PUT /api/test-runs/r1/results/c1": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/test-runs/r1");
  const result = await screen.findByLabelText("Result of test case 1");
  expect(screen.getByRole("button", { name: "Finish the run" })).toBeDisabled();
  const away = screen.getByRole("link", { name: "Open the application" });
  expect(away).toHaveAttribute("rel", "noopener noreferrer");
  await user.selectOptions(result, "failed");
  // A new defect needs its own words. A known one does not.
  expect(screen.getByLabelText("What is wrong")).toBeRequired();
  await user.selectOptions(screen.getByLabelText("Defect"), "f1");
  expect(screen.queryByLabelText("What is wrong")).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("What happened"), "Nothing");
  await user.click(screen.getByRole("button", { name: /^Save the result/ }));
  await waitFor(() => expect(sent).toEqual([{ outcome: "failed", note: "Nothing", defect_id: "f1", defect: null }]));
});

it("offers only the steps the service allows, and needs a reason for some", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("qa.signoff"),
    "GET /api/defects/f1": () => [200, DEFECT],
    "POST /api/defects/f1/steps": async (r) => {
      sent.push(await r.json());
      return sent.length > 1 ? [204, null] : [409, problem("no_new_build")];
    },
  });
  const user = open("/defects/f1");
  expect(await screen.findByText("It stops the release until it is closed.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Tested again, it is gone" })).not.toBeInTheDocument();
  const refuse = screen.getByRole("button", { name: "It is not a defect" });
  expect(refuse).toBeDisabled();
  await user.type(screen.getByLabelText("Note"), "As agreed");
  await user.click(refuse);
  expect(await screen.findByText("It can only be tested again on a newer build.")).toBeInTheDocument();
  expect(sent).toEqual([{ step: "not_a_defect", note: "As agreed", row_version: 4 }]);
});

it("refuses more than five pictures before anything is sent", async () => {
  const fetched = vi.fn();
  serve({ ...staff("storyboard.edit"), "GET /api/deliverables/d1/quality": () => [200, QUALITY], "POST /api/uploads": () => [500, fetched()] });
  const user = open("/projects/p1/items/d1/tests");
  await user.click(await screen.findByRole("button", { name: "Report a defect" }));
  const form = within(screen.getByRole("dialog"));
  await user.upload(form.getByLabelText("Pictures"), Array.from({ length: 6 }, (_, i) => new File(["x"], `${i}.png`, { type: "image/png" })));
  expect(form.getByText("Choose no more than 5 pictures.")).toBeInTheDocument();
  await user.click(form.getByRole("button", { name: "Report a defect" }));
  expect(fetched).not.toHaveBeenCalled();
});
