import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "retail", name: "Retail", kind: "client" };
const who = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, org: CLIENT, is_swift: false, capabilities }],
  "GET /api/org": () => [200, CLIENT],
});
const OVERVIEW = {
  quarter: "2026-Q4", quarters: ["2026-Q4", "2026-Q3"], until: "2026-12-23", answered: 12, unanswered: 3, minimum: 5,
  courses: [{ id: "c1", title: "Pump", language: "en", started: 9, completed: null, rating: null, gain: 21 }],
  needs: [{ reason: "NO_APPROVED_MATCH", about: "cold-box", language: "en", times: 3 }],
  definitions: { period: "One quarter.", hidden: "Fewer than 5 people.", started: "s", completed: "c", survey: "v", gain: "g", answers: "a", needs: "n" },
};

it("says that a figure is hidden, and never shows it as nought", async () => {
  serve({ ...who("analytics.view"), "GET /api/impact": () => [200, OVERVIEW] });
  open("/impact");
  const row = (await screen.findByRole("link", { name: "Pump" })).closest("tr");
  if (!row) throw new Error("no row");
  expect(within(row).getByText("Hidden: too few people")).toBeInTheDocument();
  expect(within(row).getByText("+21")).toBeInTheDocument();
  expect(within(row).getByText("No figure")).toBeInTheDocument();
  expect(screen.getByText("Fewer than 5 people.")).toBeInTheDocument();
});

it("asks for another quarter by its name", async () => {
  const asked: (string | null)[] = [];
  serve({
    ...who("analytics.view"),
    "GET /api/impact": (r) => {
      const quarter = new URL(r.url).searchParams.get("quarter");
      asked.push(quarter);
      return [200, { ...OVERVIEW, quarter: quarter ?? OVERVIEW.quarter }];
    },
  });
  const user = open("/impact");
  await user.selectOptions(await screen.findByLabelText("Quarter"), "2026-Q3");
  await waitFor(() => expect(asked).toEqual([null, "2026-Q3"]));
});

it("shows a manager who may need help, and asks once", async () => {
  const course = { enrolment_id: "e1", title: "Pump", language: "en", due_on: "2026-12-01", last_active_at: null, signs: ["overdue"], nudged_at: null as string | null };
  const seen = serve({
    ...who("team.view", "learner.nudge"),
    "GET /api/team": () => [200, [{ user_id: "u9", name: "Tunga", work_role: null, stuck: [course], observations: 2 }]],
    "POST /api/team/nudges/e1": () => {
      course.nudged_at = new Date().toISOString();
      return [204, null];
    },
  });
  const user = open("/team");
  expect(await screen.findByText("Overdue")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Ask them to go on" }));
  expect(await screen.findByText(/You can ask again after a week/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Ask them to go on" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Observe Tunga" })).not.toBeInTheDocument();
  expect(seen.filter((r) => r.method === "POST" && r.url.includes("nudges"))).toHaveLength(1);
});

it("imports business figures with a button that names them, after a check", async () => {
  const kpi = { id: "k1", code: "DAMAGE", name: "Damaged parcels", unit: "%", better: "down", course_id: null, row_version: 1, values: [{ month: "2026-10", value: 3.4 }] };
  const sent: unknown[] = [];
  serve({
    ...who("analytics.view", "report.export"),
    "GET /api/impact": () => [200, OVERVIEW],
    "GET /api/kpis": () => [200, [kpi]],
    "POST /api/kpis/import": async (r) => {
      const body = (await r.clone().json()) as { dry_run: boolean };
      sent.push(body.dry_run);
      return [200, { rows: 1, changed: 1, applied: !body.dry_run, problems: [] }];
    },
  });
  const user = open("/impact?view=figures");
  await user.upload(await screen.findByLabelText("File"), new File(["code,month,value\nDAMAGE,2026-11,3.1"], "figures.csv", { type: "text/csv" }));
  await user.click(screen.getByRole("button", { name: "Check the file" }));
  await user.click(await screen.findByRole("button", { name: "Import these values" }));
  expect(await screen.findByText("Imported. Rows: 1. Values changed: 1.")).toBeInTheDocument();
  expect(sent).toEqual([true, false]);
});
