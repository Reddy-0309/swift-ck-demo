import { screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve } from "@/app/testing";

const CLIENT = { ...ORG, id: "acme", kind: "client", name: "Acme" };
const LEARNER = { ...ME, org: CLIENT, is_swift: false, roles: ["worker"], capabilities: ["course.learn"] };
const STAFF = { ...ME, org: CLIENT, is_swift: false, roles: ["learning_lead"], capabilities: ["course.manage"] };
const OFF = { rewards: false, leaderboard: false, feed: false, questions: false, points: 0, days_in_a_row: 0, badges: [], on_leaderboard: false, teams: [] };
const HOME = {
  "GET /api/me": () => [200, LEARNER] as [number, unknown],
  "GET /api/learn": () => [200, { mine: [], catalogue: [] }] as [number, unknown],
  "GET /api/learn/sessions": () => [200, []] as [number, unknown],
  "GET /api/learn/certificates": () => [200, []] as [number, unknown],
  "GET /api/learn/skills": () => [200, []] as [number, unknown],
};

it("shows nothing extra, and asks for nothing extra, while it is off", async () => {
  const seen = serve({ ...HOME, "GET /api/learn/extras": () => [200, OFF] });
  open("/learn");
  expect(await screen.findByText("Your courses")).toBeVisible();
  await waitFor(() => expect(seen.some((r) => r.url.endsWith("/extras"))).toBe(true));
  expect(screen.queryByText("What you have earned")).toBeNull();
  expect(seen.some((r) => r.url.includes("/feed"))).toBe(false);
});

it("lists a team only when enough people take part, and joining is the person's own choice", async () => {
  const extras = {
    ...OFF, rewards: true, leaderboard: true, points: 60, days_in_a_row: 2, badges: ["course_1"],
    teams: [{ name: "Night shift", enough: false, ranks: [] }],
  };
  const seen = serve({ ...HOME, "GET /api/learn/extras": () => [200, extras], "PUT /api/learn/leaderboard": () => [204, null] });
  const user = open("/learn");
  expect(await screen.findByText("First course finished")).toBeVisible();
  expect(screen.getByText(/Too few people take part/)).toBeVisible();
  const box = screen.getByLabelText("Show my name and points to my team");
  expect(box).not.toBeChecked();
  await user.click(box);
  await waitFor(() => expect(seen.some((r) => r.method === "PUT")).toBe(true));
  expect(await seen.find((r) => r.method === "PUT")?.json()).toEqual({ on: true });
});

it("keeps a refresher on the screen until the person has read the answer", async () => {
  const card = {
    id: "f1", title: "Tyres", text: "Press each tyre.", language: "en", guide_key: null,
    question: { id: "q", kind: "single", prompt: "How often?", choices: [{ id: "a", text: "Daily" }, { id: "b", text: "Never" }] },
  };
  let cards = [card];
  const seen = serve({
    ...HOME,
    "GET /api/learn/extras": () => [200, { ...OFF, feed: true }],
    "GET /api/learn/feed": () => [200, cards],
    "POST /api/learn/feed/f1": () => {
      cards = [];
      return [200, { right: false, answer: "Daily", explanation: "Tyres lose air." }];
    },
  });
  const user = open("/learn");
  await user.click(await screen.findByLabelText("Never"));
  await user.click(screen.getByRole("button", { name: "Check the answer" }));
  expect(await screen.findByText("Tyres lose air.")).toBeVisible();
  expect(await seen.find((r) => r.method === "POST" && r.url.endsWith("/f1"))?.json()).toEqual({ answer: { question_id: "q", choices: ["b"] } });
  await user.click(screen.getByRole("button", { name: "Next one" }));
  await waitFor(() => expect(screen.queryByText("Two-minute refreshers")).toBeNull());
});

it("does not show a question to others without an answer", async () => {
  serve({
    "GET /api/me": () => [200, STAFF],
    "GET /api/course-questions": () => [200, [{ id: "q1", course: "Pumps", text: "Which oil?", learner: "Asha", asked_at: "2027-01-01T00:00:00Z", answer: "", state: "waiting" }]],
  });
  const user = open("/engagement");
  const show = await screen.findByRole("button", { name: "Answer and show to the course" });
  expect(show).toBeDisabled();
  await user.type(screen.getByLabelText("Answer"), "SAE 40");
  expect(show).toBeEnabled();
});
