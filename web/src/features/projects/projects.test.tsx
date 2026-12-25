import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const CLIENT = { ...ORG, id: "bank", name: "Bank", kind: "client" };
const staff = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, CLIENT],
});
const reader: Record<string, Handler> = {
  "GET /api/me": () => [200, { ...ME, is_swift: false, roles: ["client_reviewer"], capabilities: ["review.comment"], org: CLIENT }],
  "GET /api/org": () => [200, CLIENT],
};
const FORMATS: Schemas["FormatOut"][] = [
  { code: "video", kind: "video", tools: ["camera"], stages: ["Script", "Published"], working_days: 7 },
  { code: "course", kind: "course", tools: ["rise", "platform"], stages: ["Storyboard", "Published"], working_days: 12 },
];
const BRIEF: Schemas["BriefOut"] = {
  id: "b1", by: "Arjun", updated_at: "2030-01-01T00:00:00Z", row_version: 4, working_days: 12, missing: ["audience"],
  answers: {
    title: "Forklift safety", goal: "Fewer incidents", audience: "", devices: ["phone"], languages: ["en"], format: "course", tool: "rise",
    deliverables: [{ title: "Module 1", kind: null }], launch_on: null, timezone: "Asia/Kolkata", workdays: [1, 2, 3, 4, 5], day_starts: "09:00:00",
    day_ends: "18:00:00", holidays: ["2030-01-26"],
  },
};
const STAGES = ["Storyboard", "Build", "Published"].map((title, i) => ({ id: `s${i}`, title, days: 2, gate: i === 0 ? ("client" as const) : ("none" as const), rounds: 2 }));
const ITEM: Schemas["DeliverableOut"] = {
  id: "d1", title: "Module 1", kind: "course", language: "en", stage_id: "s0", due_at: "2030-01-04T12:30:00Z", overdue: false, finished_at: null, planned_end: "2030-01-10T12:30:00Z",
  build_id: "x1", course_id: null, guide_id: null, blockers: [], open_comments: 0, round: 1, rounds: 2, row_version: 3, tasks: [],
} as unknown as Schemas["DeliverableOut"];
const PROJECT = {
  id: "p1", code: "BANK-0001", title: "Forklift safety", state: "active", stages: STAGES, deliverables: [ITEM], timezone: "Asia/Kolkata", workdays: [1, 2, 3, 4, 5],
  day_starts: "09:00:00", day_ends: "18:00:00", holidays: [], crew: [], launch_on: null, languages: ["en"], goal: "", audience: "", devices: [], retainer_hours: 0,
  row_version: 1, format: "course", tool: "rise", manager: "Arjun", late: false,
  start: { needed: false, missing: [] as string[], nda_signed: false, order: null, waived_by: null, waived_at: null, waived_reason: "", may_waive: false },
};
const PIN = {
  id: "c1", build_id: "x1", build: 1, category: "design", anchor: { page: 1, x: 0.25, y: 0.75 }, body: "Too small", state: "open", by: "Harish", by_client: true,
  may_verify: true, created_at: "2030-01-01T00:00:00Z", replies: [], row_version: 1,
};
const BUILD: Schemas["ClientBuild"] = {
  address: null, version: null, id: "x1", number: 2, kind: "pdf", note: "Please look", shared_at: "2030-01-01T00:00:00Z", project: "Forklift safety", deliverable: "Module 1", stage: "Storyboard",
  language: "en", fingerprint: "ab12cd34", superseded: false, may_sign: true, pages: [{ number: 1, width: 640, height: 360, url: "/p1.jpg" }], scenes: [], sign_offs: [],
  pins: [PIN],
};

it("opens an interrupted needs form where it was left, and saves before it goes on", async () => {
  const saved: Schemas["BriefSave"][] = [];
  serve({
    ...staff("project.manage"),
    "GET /api/project-formats": () => [200, FORMATS],
    "GET /api/briefs/b1": () => [200, BRIEF],
    "PUT /api/briefs/b1": async (r) => {
      const body = (await r.json()) as Schemas["BriefSave"];
      saved.push(body);
      return [200, { ...BRIEF, answers: body.answers, missing: [], row_version: 5 }];
    },
  });
  const user = open("/projects/new/b1?step=people");
  expect(await screen.findByRole("heading", { name: "Forklift safety", level: 1 })).toBeInTheDocument();
  expect(screen.getByLabelText("Phone")).toBeChecked();
  await user.type(screen.getByLabelText(/^Who learns with it/), "Dock operators");
  expect(screen.getByRole("status", { name: "" })).toHaveTextContent("This step is not saved yet.");
  await user.click(screen.getByRole("button", { name: "Save and continue" }));

  expect(await screen.findByLabelText("Authoring tool")).toHaveValue("rise");
  expect(saved).toHaveLength(1);
  expect(saved[0]).toMatchObject({ row_version: 4, answers: { audience: "Dock operators", title: "Forklift safety", holidays: ["2030-01-26"] } });
  expect(screen.getByText(/Storyboard, Published/)).toBeInTheDocument();
  // Another format has other tools, so the old choice does not stay by accident.
  await user.selectOptions(screen.getByLabelText("Format"), "video");
  expect(screen.getByLabelText("Authoring tool")).toHaveValue("");
});

it("names what a project still needs and leads to that step", async () => {
  serve({ ...staff("project.manage"), "GET /api/project-formats": () => [200, FORMATS], "GET /api/briefs/b1": () => [200, BRIEF] });
  const user = open("/projects/new/b1?step=check");
  await user.click(await screen.findByRole("button", { name: "the learners" }));
  expect(await screen.findByLabelText(/^Who learns with it/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Create project" })).not.toBeInTheDocument();
});

it("moves a card with the keyboard alone, one stage at a time", async () => {
  const moves: unknown[] = [];
  serve({
    ...staff("project.manage", "milestone.manage"),
    "GET /api/projects/p1": () => [200, PROJECT],
    "POST /api/deliverables/d1/move": async (r) => {
      moves.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/projects/p1");
  const button = await screen.findByRole("button", { name: "Move Module 1" });
  button.focus();
  await user.keyboard("{Enter}");
  const form = await screen.findByRole("dialog", { name: "Move Module 1" });
  const to = within(form).getByLabelText("Move to");
  expect(within(to).getAllByRole("option").map((o) => o.textContent)).toEqual(["Build"]);
  within(form).getByRole("button", { name: "Move" }).focus();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(moves).toEqual([{ stage_id: "s1", note: "", row_version: 3 }]));
});

it("says what holds a card back, and does not offer to skip it", async () => {
  const held = { ...PROJECT, deliverables: [{ ...ITEM, blockers: ["tasks_open", "client_signoff_missing"] }] };
  serve({ ...staff("project.manage", "milestone.manage"), "GET /api/projects/p1": () => [200, held] });
  const user = open("/projects/p1");
  await user.click(await screen.findByRole("button", { name: "Move Module 1" }));
  const form = screen.getByRole("dialog", { name: "Move Module 1" });
  expect(within(form).getByText("The client signs off the newest build")).toBeInTheDocument();
  expect(within(form).getByRole("button", { name: "Move" })).toBeDisabled();
});

it("keeps a comment on the same place at every size, with a mouse or the arrow keys", async () => {
  const sent: unknown[] = [];
  serve({
    ...reader,
    "GET /api/client/builds/x1": () => [200, BUILD],
    "POST /api/client/builds/x1/comments": async (r) => {
      sent.push(await r.json());
      return [201, { id: "c2" }];
    },
  });
  const user = open("/reviews/builds/x1");
  const pin = await screen.findByRole("button", { name: "Comment 1: Too small" });
  // A share of the picture, never pixels.
  expect(pin).toHaveStyle({ insetInlineStart: "25%", insetBlockStart: "75%" });

  const surface = screen.getByTestId("surface");
  const box = surface.parentElement as HTMLElement;
  for (const width of [320, 1280]) {
    vi.spyOn(box, "getBoundingClientRect").mockReturnValue(new DOMRect(10, 20, width, width / 2));
    fireEvent.click(surface, { clientX: 10 + width / 2, clientY: 20 + width / 8 });
    expect(await screen.findByRole("button", { name: /^Place of the new comment: 50 percent across, 25 percent down/ })).toBeInTheDocument();
  }
  screen.getByRole("button", { name: /^Place of the new comment/ }).focus();
  await user.keyboard("{ArrowRight}{Shift>}{ArrowDown}{/Shift}");
  expect(screen.getByRole("button", { name: /51 percent across, 35 percent down/ })).toHaveFocus();
  await user.type(screen.getByLabelText("Your comment"), "Move this");
  await user.click(screen.getByRole("button", { name: "Add comment" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  // A client is never asked for, and never sends, anything about the team's side.
  expect(sent[0]).toEqual({ category: "content", body: "Move this", anchor: { page: 1, x: expect.closeTo(0.51) as number, y: expect.closeTo(0.35) as number } });
  expect(screen.queryByText("Team only")).not.toBeInTheDocument();
});

it("lets a client ask for changes only with a reason", async () => {
  const sent: unknown[] = [];
  serve({
    ...reader,
    "GET /api/client/builds/x1": () => [200, BUILD],
    "POST /api/client/builds/x1/decision": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/reviews/builds/x1");
  await user.click(await screen.findByRole("button", { name: "Ask for changes" }));
  expect(screen.getByText("Say what should change.")).toBeInTheDocument();
  expect(sent).toEqual([]);
  await user.type(screen.getByLabelText(/^Note/), "Bigger text");
  await user.click(screen.getByRole("button", { name: "Ask for changes" }));
  await waitFor(() => expect(sent).toEqual([{ decision: "changes", note: "Bigger text" }]));
});

it("offers no release before every check is done, and none to the producer", async () => {
  const check = (code: string, state: string | null) => ({ code, state, automatic: false, evidence: "", evidence_url: null, by: null, at: null });
  let release = { build_id: "x1", number: 2, fingerprint: "ab12cd34", newest: true, ready: false, may_sign: true, sign_offs: [], checks: [check("keyboard", null), check("contrast", "pass")] };
  serve({ ...staff("qa.signoff"), "GET /api/builds/x1/release": () => [200, release] });
  const user = open("/builds/x1/release");
  expect(await screen.findByText("1 checks are open or failed.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Release this build" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Fill in Keyboard only" }));
  expect(screen.getByRole("dialog", { name: "Keyboard only" })).toBeInTheDocument();

  document.body.innerHTML = "";
  release = { ...release, may_sign: false, ready: true };
  open("/builds/x1/release");
  expect(await screen.findByText(/Somebody else has to check and sign it/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Release this build" })).not.toBeInTheDocument();
});

const TASK = {
  id: "t1", title: "Draw the vests", stage_id: "s0", required: true, owner_ref: "r1", owner: "Asha", reviewer_ref: "r2", reviewer: "Arjun", priority: "high", state: "review",
  needs: [], waits_for: [], too_early: false, files: 0, progress: 90, hours: 6, starts_on: null, due_on: "2030-01-04", status: "review", steps: ["approve", "return"], overdue: false, done: false, done_by: null, row_version: 4,
  project_id: "p1", project: "Forklift safety", project_code: "BANK-0001", deliverable_id: "d1", deliverable: "Module 1", stage: "Storyboard", mine: true,
} satisfies Schemas["TaskListed"];

it("lets the reviewer send a task back only with a reason", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("storyboard.edit"),
    "GET /api/project-tasks": () => [200, { tasks: [TASK, { ...TASK, id: "t2", title: "Not mine", status: "overdue", mine: false }], people: [] }],
    "POST /api/project-tasks/t1/steps": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/tasks");
  // The status is in words, not only in a colour.
  expect(await screen.findByText("In review")).toBeInTheDocument();
  expect(screen.queryByText("Not mine")).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Workload" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Update Draw the vests" }));
  const form = within(screen.getByRole("dialog"));
  expect(form.getByRole("button", { name: "Send back" })).toBeDisabled();
  await user.type(form.getByLabelText(/^Note/), "The colour is wrong");
  await user.click(form.getByRole("button", { name: "Send back" }));
  await waitFor(() => expect(sent).toEqual([{ step: "return", progress: 90, note: "The colour is wrong", row_version: 4 }]));
});

it("shows project managers who has how much to do", async () => {
  const people = [{ name: "Asha", open: 3, overdue: 1, risk: 1, hours: 7.5, unestimated: 2 }, { name: null, open: 1, overdue: 0, risk: 0, hours: 0, unestimated: 1 }];
  serve({ ...staff("project.manage"), "GET /api/project-tasks": () => [200, { tasks: [], people }] });
  open("/tasks?view=people");
  expect(await screen.findByText("7.5, and 2 tasks without an estimate")).toBeInTheDocument();
  expect(screen.getByText("Nobody")).toBeInTheDocument();
});

it("offers no tick for a task that a reviewer has to approve", async () => {
  const task = { ...TASK, steps: ["start"] };
  const plain = { ...TASK, id: "t3", title: "Order paper", reviewer_ref: null, reviewer: null, status: "todo", state: "todo" };
  serve({
    ...staff("storyboard.edit"),
    "GET /api/projects/p1": () => [200, { ...PROJECT, deliverables: [{ ...ITEM, tasks: [task, plain] }] }],
    "GET /api/deliverables/d1/builds": () => [200, []],
  });
  open("/projects/p1/items/d1");
  expect(await screen.findByRole("checkbox", { name: "Order paper" })).toBeInTheDocument();
  expect(screen.queryByRole("checkbox", { name: "Draw the vests" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Update Draw the vests" })).toBeInTheDocument();
});

it("shows the service's reason when a change was made elsewhere first", async () => {
  serve({
    ...staff("project.manage", "milestone.manage"),
    "GET /api/projects/p1": () => [200, PROJECT],
    "POST /api/deliverables/d1/move": () => [409, problem("stale")],
  });
  const user = open("/projects/p1");
  await user.click(await screen.findByRole("button", { name: "Move Module 1" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move" }));
  expect(await within(screen.getByRole("dialog")).findByRole("alert")).toBeInTheDocument();
});

const HELD = { needed: true, missing: ["nda_missing", "order_missing"], nda_signed: false, order: null, waived_by: null, waived_at: null, waived_reason: "", may_waive: false };
const ORDER = { id: "o1", reference: "PO/7", quotation: "BANK-Q0001", title: "Forklift course" };

it("shows what holds the start, and links a checked order", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("project.manage", "milestone.manage"),
    "GET /api/projects/p1": () => [200, { ...PROJECT, start: sent.length ? { ...HELD, missing: [], nda_signed: true, order: ORDER } : HELD }],
    "GET /api/project-orders": () => [200, [ORDER]],
    "PUT /api/projects/p1/order": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/projects/p1");
  expect(await screen.findByText("Work stays in the first stage until both papers are there.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Let work go on" })).not.toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Link this order" }));
  expect(await screen.findByText("Agreement signed. Purchase order PO/7 for BANK-Q0001.")).toBeInTheDocument();
  expect(sent).toEqual([{ order_id: "o1", row_version: 1 }]);
});

it("lets an administrator decide without opening the work", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("start.waive"),
    "GET /api/projects/p1": () => [200, { ...PROJECT, start: { ...HELD, may_waive: true } }],
    "GET /api/projects/p1/history": () => [200, []],
    "POST /api/projects/p1/waive-start": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/projects/p1");
  await user.type(await screen.findByLabelText(/Why it may start without them/), "Order promised for Monday");
  expect(screen.queryByRole("link", { name: "Board" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Link this order" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Let work go on" }));
  await waitFor(() => expect(sent).toEqual([{ reason: "Order promised for Monday", row_version: 1 }]));
});
