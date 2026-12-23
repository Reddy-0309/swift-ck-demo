import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, problem, serve } from "@/app/testing";
import { momentOf, wallTime } from "@/lib/format";

const CLIENT = { ...ORG, id: "acme", kind: "client", name: "Acme" };
const STAFF = { ...ME, org: CLIENT, is_swift: false, roles: ["client_admin"], capabilities: ["session.manage", "session.run"] };
const LEARNER = { ...ME, org: CLIENT, is_swift: false, roles: ["worker"], capabilities: ["course.learn"] };
const LISTED = {
  id: "s1", title: "Forklift day", course: "Forklifts", language: "en", place: "Hub 4", meeting_url: null, instructor: "Ravi", instructor_id: "i1",
  starts_at: "2027-01-12T04:30:00Z", ends_at: "2027-01-12T06:30:00Z", capacity: 2, booked: 2, waiting: 1, attended: 0, cancelled: false, row_version: 3,
};
const PERSON = { user_id: "p1", name: "Asha", login_id: "w.asha", state: "booked", attended: null, marked_at: null, by_code: null };
const CARD = {
  id: "s1", title: "Forklift day", language: "en", course_id: "c1", place: "Hub 4", online: false, link: null, instructor: "Ravi", starts_at: LISTED.starts_at,
  ends_at: LISTED.ends_at, timezone: "Asia/Kolkata", seats_left: 1, mine: null, attended: null, cancelled: false, may_rate: false,
};

it("reads typed times as the organisation's, also when its clocks change", () => {
  expect(momentOf("2027-01-12T10:00", "Asia/Kolkata")).toBe("2027-01-12T04:30:00.000Z");
  expect(momentOf("2027-03-28T02:30", "Europe/London")).toBe("2027-03-28T01:30:00.000Z");
  expect(momentOf("2027-03-28T00:30", "Europe/London")).toBe("2027-03-28T00:30:00.000Z");
  expect(momentOf("2027-07-01T09:00", "America/New_York")).toBe("2027-07-01T13:00:00.000Z");
  expect(wallTime("2027-01-12T18:35:00Z", "Asia/Kolkata")).toBe("2027-01-13T00:05");
});

it("plans a session in the organisation's time", async () => {
  const seen = serve({
    "GET /api/me": () => [200, STAFF],
    "GET /api/sessions": () => [200, []],
    "GET /api/session-choices": () => [200, { steps: [{ course_id: "c1", course: "Forklifts", step_key: "k1", step: "Practice" }], instructors: [] }],
    "POST /api/sessions": () => [201, { id: "s1" }],
  });
  const user = open("/sessions");
  await user.click(await screen.findByRole("button", { name: "Plan a session" }));
  const form = within(await screen.findByRole("dialog"));
  await user.selectOptions(await form.findByLabelText("Course part"), "Forklifts: Practice");
  await user.type(form.getByLabelText("Title"), "Forklift day");
  await user.type(form.getByLabelText("Starts"), "2027-01-12T10:00");
  await user.type(form.getByLabelText("Ends"), "2027-01-12T12:00");
  await user.type(form.getByLabelText("Place"), "Hub 4");
  await user.click(form.getByRole("button", { name: "Plan a session" }));
  await waitFor(() => expect(seen.some((r) => r.method === "POST" && r.url.endsWith("/api/sessions"))).toBe(true));
  const sent = seen.find((r) => r.method === "POST" && r.url.endsWith("/api/sessions"));
  expect(await sent?.json()).toMatchObject({ course_id: "c1", step_key: "k1", starts_at: "2027-01-12T04:30:00.000Z", meeting_url: null, capacity: 20 });
});

it("marks attendance by hand and keeps feedback hidden while few have given it", async () => {
  const seen = serve({
    "GET /api/me": () => [200, STAFF],
    "GET /api/sessions/s1": () => [200, { ...LISTED, people: [PERSON], ratings: 1, average: null, comments: [] }],
    "PUT /api/sessions/s1/people/p1/attendance": () => [204, null],
  });
  const user = open("/sessions/s1");
  expect(await screen.findByText(/2 of 2 seats taken, 1 waiting/)).toBeVisible();
  expect(screen.getByText(/Feedback appears when enough people/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Mark Asha present" }));
  await waitFor(() => expect(seen.some((r) => r.method === "PUT")).toBe(true));
  expect(await seen.find((r) => r.method === "PUT")?.json()).toEqual({ attended: true });
});

it("sends the code after the # when a phone opens the check-in address", async () => {
  const seen = serve({ "GET /api/me": () => [200, LEARNER], "POST /api/learn/check-in": () => [204, null] });
  open("/check-in/s1#ABC234");
  expect(await screen.findByText("You are checked in.")).toBeVisible();
  const sent = seen.filter((r) => r.url.endsWith("/api/learn/check-in"));
  expect(sent).toHaveLength(1);
  expect(await sent[0]?.json()).toEqual({ session_id: "s1", code: "ABC234" });
});

it("explains an old code in the learner's language", async () => {
  serve({ "GET /api/me": () => [200, { ...LEARNER, language: "hi" }], "POST /api/learn/check-in": () => [422, problem("code_expired")] });
  open("/check-in/s1#OLD");
  expect(await screen.findByRole("alert")).toHaveTextContent("यह कोड बदल गया है");
});

it("offers a seat, or the waiting list when it is full", async () => {
  const step = { id: "k1", title: "Practice", kind: "session", required: true, minutes: 0, status: "open", best_score: null, guides: [] };
  const seen = serve({
    "GET /api/me": () => [200, LEARNER],
    "GET /api/learn/courses/c1": () => [200, { id: "c1", title: "Forklifts", language: "en", status: "started", content: [step], waits_for: [] }],
    "GET /api/learn/courses/c1/steps/k1": () => [
      200,
      { id: "k1", title: "Practice", kind: "session", done: false, note: "Wear boots", sessions: [CARD, { ...CARD, id: "s2", seats_left: 0 }] },
    ],
    "POST /api/learn/courses/c1/steps/k1/sessions/s1": () => [200, { state: "booked" }],
  });
  const user = open("/learn/c1/k1");
  expect(await screen.findByText("Wear boots")).toBeVisible();
  expect(screen.getByRole("button", { name: "Join the waiting list" })).toBeVisible();
  // The time on the wall at the hub, not in the time zone of the test machine.
  expect(screen.getAllByText(/10:00/)).toHaveLength(2);
  await user.click(screen.getByRole("button", { name: "Take a seat" }));
  await waitFor(() => expect(seen.some((r) => r.method === "POST" && r.url.endsWith("/sessions/s1"))).toBe(true));
});
