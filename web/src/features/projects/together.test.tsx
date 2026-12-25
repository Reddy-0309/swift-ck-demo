import { screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import type { Schemas } from "@/lib/api";

const CLIENT = { ...ORG, id: "bank", name: "Bank", kind: "client" };
const staff = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, CLIENT],
});
const TASK = {
  id: "t1", title: "Script", stage_id: "s0", required: true, owner_ref: null, owner: null, reviewer_ref: null, reviewer: null, priority: "normal", state: "todo", progress: 0,
  hours: 4, starts_on: "2030-01-02", due_on: "2030-01-10", done: false, done_by: null, overdue: false, status: "todo", steps: ["start"], row_version: 3, needs: [], waits_for: [],
  too_early: false, files: 0,
} as unknown as Schemas["StudioTaskOut"];
const VOICE = { ...TASK, id: "t2", title: "Voice", starts_on: "2030-01-08", due_on: "2030-01-20", needs: ["t1"], waits_for: ["Script"], too_early: true, steps: ["hold"], files: 2 };
const LATER = { ...TASK, id: "t3", title: "Poster", starts_on: null, due_on: null };
const PROJECT = {
  id: "p1", code: "BANK-0001", title: "Forklift safety", state: "active", timezone: "Asia/Kolkata", workdays: [1, 2, 3, 4, 5], day_starts: "09:00:00", day_ends: "18:00:00",
  stages: [{ id: "s0", title: "Storyboard", days: 2, gate: "none", rounds: 2 }], holidays: [], launch_on: null, languages: ["en"], goal: "", audience: "", devices: [],
  crew: [{ ref: "r1", name: "Arjun", roles: ["project_manager"] }], retainer_hours: 0, row_version: 7, format: "course", tool: "rise", manager: "Arjun", manager_ref: "r1", late: false,
  progress: null, unestimated: 0, start: { needed: false, missing: [], nda_signed: false, order: null, waived_by: null, waived_at: null, waived_reason: "", may_waive: false },
  deliverables: [
    {
      id: "d1", title: "Module 1", kind: "course", language: "en", stage_id: "s0", due_at: "2030-01-04T12:30:00Z", overdue: false, finished_at: null, planned_end: "2030-01-10T12:30:00Z", build_id: null, course_id: null,
      guide_id: null, blockers: [], open_comments: 0, round: 0, rounds: 0, row_version: 3, tasks: [TASK, VOICE, LATER],
    },
  ],
} as unknown as Schemas["ProjectOut"];
const project = { "GET /api/projects/p1": () => [200, PROJECT] } satisfies Record<string, Handler>;
const message = (n: number, more: Partial<Schemas["ProjectMessageOut"]> = {}): Schemas["ProjectMessageOut"] => ({
  id: `m${n}`, at: `2030-01-01T00:00:0${n}Z`, by: "Arjun", mine: false, from_client: false, text: `Message ${n}`, told: [], ...more,
});

it("says who reads a message before it is written, and sends it only there", async () => {
  const sent: unknown[] = [];
  const asked: string[] = [];
  serve({
    ...staff("project.manage"), ...project,
    "GET /api/projects/p1/messages": (r) => {
      const q = new URL(r.url).searchParams;
      asked.push(q.get("audience") ?? "");
      return [200, q.get("before") ? { messages: [message(1)], more: false } : { messages: [message(2)], more: true }];
    },
    "POST /api/projects/p1/messages": async (r) => {
      sent.push(await r.json());
      return [201, { id: "m9" }];
    },
  });
  const user = open("/projects/p1?view=messages");
  expect(await screen.findByText("The client never sees what is written here.")).toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Show earlier messages" }));
  expect(await screen.findByText("Message 1")).toBeInTheDocument();
  await user.type(screen.getByLabelText("Message to the team"), "Look at scene 1");
  await user.click(screen.getByText("Send a mail to"));
  await user.click(screen.getByLabelText("Arjun"));
  await user.click(screen.getByRole("button", { name: "Send to the team" }));
  await waitFor(() => expect(screen.getByLabelText("Message to the team")).toHaveValue(""));
  expect(sent).toEqual([{ audience: "team", text: "Look at scene 1", tell: ["r1"] }]);
  await user.click(screen.getByRole("link", { name: "The team and the client" }));
  expect(await screen.findByText("The client reads everything that is written here.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send to the client" })).toBeInTheDocument();
  expect(screen.queryByText("Send a mail to")).not.toBeInTheDocument();
  expect(asked.at(-1)).toBe("client");
});

it("keeps the text when a message does not arrive", async () => {
  serve({
    ...staff("project.manage"), ...project,
    "GET /api/projects/p1/messages": () => [200, { messages: [], more: false }],
    "POST /api/projects/p1/messages": () => [429, problem("rate_limited")],
  });
  const user = open("/projects/p1?view=messages");
  await user.type(await screen.findByLabelText("Message to the team"), "Long text");
  await user.click(screen.getByRole("button", { name: "Send to the team" }));
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.getByLabelText("Message to the team")).toHaveValue("Long text");
});

it("offers no change for notes that the client has", async () => {
  const note = { id: "n1", title: "Kick-off", held_on: "2030-01-01", present: "Asha", notes: "Start", shared_at: null, by: "Arjun", may_change: true, tasks: [], row_version: 2 };
  const shared = vi.fn();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  serve({
    ...staff("storyboard.edit"), ...project,
    "GET /api/projects/p1/meetings": () => [200, [note, { ...note, id: "n2", title: "Review", shared_at: "2030-01-02T00:00:00Z", may_change: false }]],
    "POST /api/meetings/n1/share": (r) => {
      shared(new URL(r.url).searchParams.get("row_version"));
      return [204, null];
    },
  });
  const user = open("/projects/p1?view=meetings");
  const share = await screen.findByRole("button", { name: "Share with the client: Kick-off" });
  expect(screen.queryByRole("button", { name: /Review/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Make a task/ })).not.toBeInTheDocument();
  await user.click(share);
  await waitFor(() => expect(shared).toHaveBeenCalledWith("2"));
});

it("shows the timeline as a table too, with what a task waits for", async () => {
  serve({ ...staff("qa.signoff"), ...project });
  open("/projects/p1?view=timeline");
  const table = await screen.findByRole("table", { name: "Timeline" });
  const voice = within(table).getByRole("row", { name: /Voice/ });
  expect(voice).toHaveTextContent("Script");
  expect(voice).toHaveTextContent("Starts too early");
  expect(within(table).queryByText("Poster")).not.toBeInTheDocument();
  expect(within(screen.getByRole("table", { name: "Tasks without a due date" })).getByText("Poster")).toBeInTheDocument();
});

it("does not let a waiting task be ticked, and sets the order", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("project.manage"), ...project,
    "GET /api/deliverables/d1/builds": () => [200, []],
    "PUT /api/project-tasks/t1/needs": async (r) => {
      sent.push(await r.json());
      return [409, problem("tasks_in_a_circle")];
    },
  });
  const user = open("/projects/p1/items/d1");
  expect(await screen.findByRole("checkbox", { name: "Voice" })).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "Script" })).toBeEnabled();
  expect(screen.getByText("Waits for: Script")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Order: Script" }));
  const form = within(screen.getByRole("dialog"));
  expect(form.queryByLabelText("Script")).not.toBeInTheDocument();
  await user.click(form.getByLabelText("Voice"));
  await user.click(form.getByRole("button", { name: "Save changes" }));
  expect(await form.findByText("These tasks would wait for each other.")).toBeInTheDocument();
  expect(sent).toEqual([{ needs: ["t2"], row_version: 3 }]);
});

const HOUR = { id: "h1", day: "2030-01-05", hours: 2.5, task_id: "t1", task: "Script", deliverable: "Module 1", note: "", by: "Asha", may_change: true, row_version: 1 };
const SHEET = { earliest: "2030-01-01", today: "2030-01-06", closed_on: null, entries: [HOUR], tasks: null, other: null } satisfies Schemas["TimesheetOut"];

it("shows people their own hours, and closes nothing", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("storyboard.edit"), ...project,
    "GET /api/projects/p1/hours": () => [200, SHEET],
    "POST /api/projects/p1/hours": async (r) => {
      sent.push(await r.json());
      return [201, { id: "h2" }];
    },
  });
  const user = open("/projects/p1?view=hours");
  expect(await screen.findByRole("heading", { name: "Your hours" })).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: /^Change: 5 Jan 2030/ })).toBeInTheDocument();
  expect(screen.queryByText("Close hours")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Write down hours" }));
  const form = within(screen.getByRole("dialog"));
  await user.type(form.getByLabelText("Hours"), "1.25");
  await user.selectOptions(form.getByLabelText("Task"), "Voice");
  await user.click(form.getByRole("button", { name: "Write down hours" }));
  await waitFor(() => expect(sent).toEqual([{ day: "2030-01-06", hours: 1.25, task_id: "t2", note: "" }]));
});

it("shows project managers all hours beside the estimates, without changing any", async () => {
  const sent: unknown[] = [];
  const spent = { task_id: "t1", task: "Script", deliverable: "Module 1", estimated: 2, spent: 2.5, done: false };
  serve({
    ...staff("project.manage"), ...project,
    "GET /api/projects/p1/hours": () => [200, { ...SHEET, entries: [{ ...HOUR, may_change: false }], tasks: [spent], other: 1 }],
    "POST /api/projects/p1/hours/close": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/projects/p1?view=hours");
  expect(await screen.findByText("More than estimated")).toBeInTheDocument();
  expect(screen.getByText("Asha")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Change:/ })).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("Closed up to"), "2030-01-05");
  await user.click(screen.getByRole("button", { name: "Save the day" }));
  await waitFor(() => expect(sent).toEqual([{ day: "2030-01-05", row_version: 7 }]));
});

it("copies a lesson only after somebody confirmed it", async () => {
  const sent: unknown[] = [];
  const lesson = { id: "l1", title: "Voice first", happened: "Twice", advice: "Once", by: "Asha", created_at: "2030-01-01T00:00:00Z", shared_at: null, may_change: false, may_share: true, row_version: 2 };
  serve({
    ...staff("qa.signoff"), ...project,
    "GET /api/projects/p1/lessons": () => [200, [lesson]],
    "POST /api/lessons/l1/share": async (r) => {
      sent.push(await r.json());
      return [409, problem("points_to_the_client")];
    },
  });
  const user = open("/projects/p1?view=lessons");
  await user.click(await screen.findByRole("button", { name: "Copy for everybody at Swift: Voice first" }));
  const form = within(screen.getByRole("dialog"));
  await user.click(form.getByRole("button", { name: "Copy it" }));
  expect(sent).toEqual([]);
  await user.click(form.getByRole("checkbox"));
  await user.click(form.getByRole("button", { name: "Copy it" }));
  expect(await form.findByText(/^The text contains the client's name/)).toBeInTheDocument();
  expect(sent).toEqual([{ nothing_of_the_client: true, row_version: 2 }]);
});

it("searches past work without putting the words into the address", async () => {
  const asked: unknown[] = [];
  const hit = { id: "x1", project_id: "p1", project: "Forklift safety", deliverable_id: "d1", title: "Module 1", snippet: "…vest…", at: "2030-01-01T00:00:00Z" };
  serve({
    ...staff("storyboard.edit"),
    "POST /api/past-work": async (r) => {
      asked.push(await r.json());
      const hits = [{ ...hit, kind: "storyboard" }, { ...hit, id: "c1", kind: "collection", project_id: null, project: null, deliverable_id: null, title: "Voice first" }];
      return [200, { hits, more: false, may_withdraw: false }];
    },
  });
  const user = open("/past-work");
  await user.type(await screen.findByLabelText("Words"), "vest");
  await user.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByRole("heading", { name: "Results" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Module 1" })).toHaveAttribute("href", "/builds/x1");
  expect(screen.queryByRole("link", { name: "Voice first" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Withdraw/ })).not.toBeInTheDocument();
  expect(asked).toEqual([{ text: "" }, { text: "vest" }]);
  expect(location.search).toBe("");
});

it("shows clients the shared notes and messages, and no choice of readers", async () => {
  const sent: unknown[] = [];
  serve({
    "GET /api/me": () => [200, { ...ME, is_swift: false, roles: ["client_reviewer"], capabilities: ["review.comment"], org: CLIENT }],
    "GET /api/org": () => [200, CLIENT],
    "GET /api/client/projects": () => [200, [{ id: "p1", code: "BANK-0001", title: "Forklift safety", state: "active", launch_on: null, stages: ["A", "B"], deliverables: [] }]],
    "GET /api/client/projects/p1/messages": () => [200, { messages: [message(1)], more: false }],
    "GET /api/client/projects/p1/meetings": () => [200, [{ id: "n1", title: "Kick-off", held_on: "2030-01-01", present: "", notes: "Three rules", shared_at: "2030-01-02T00:00:00Z" }]],
    "GET /api/client/projects/p1/changes": () => [200, { project: "Forklift safety", retainer: { month: "2030-01", hours: 0, used: 0 }, changes: [] }],
    "POST /api/client/projects/p1/messages": async (r) => {
      sent.push(await r.json());
      return [201, { id: "m2" }];
    },
  });
  const user = open("/reviews/projects/p1");
  expect(await screen.findByText("Three rules")).toBeInTheDocument();
  expect(await screen.findByText("Message 1")).toBeInTheDocument();
  expect(screen.queryByText("Who reads it")).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("Message to the project team"), "Thank you");
  await user.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(sent).toEqual([{ text: "Thank you" }]));
});
