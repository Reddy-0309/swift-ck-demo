import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";
import { clock } from "@/lib/format";
import { Watched } from "./watched";

const CLIENT = { ...ORG, id: "acme", kind: "client", name: "Acme" };
const LEARNER = { ...ME, org: CLIENT, is_swift: false, roles: ["worker"], capabilities: ["course.learn", "knowledge.query"] };
const STEP = { id: "s1", title: "Quiz", kind: "quiz", required: true, minutes: 0, status: "open", best_score: null, guides: [] };
const COURSE = {
  id: "c1", code: "C1", title: "Pumps", description: "", language: "en", track: "general", status: "started", due_on: null, completed_at: null,
  steps: 1, steps_done: 0, waits_for: [], ordered: true, newer_version: false, content: [STEP],
};
const AT = "/api/learn/courses/c1/steps/s1";
const step = (content: object): Record<string, Handler> => ({
  "GET /api/me": () => [200, LEARNER],
  "GET /api/learn/courses/c1": () => [200, COURSE],
  [`GET ${AT}`]: () => [200, { id: "s1", title: "Quiz", kind: "quiz", done: false, ...content }],
});

it("counts only what really played", () => {
  const w = new Watched();
  for (const at of [0, 0.25, 0.5, 0.75]) w.tick(at, 1);
  // A jump ahead: the part between is not watched.
  w.stop();
  w.tick(20, 1);
  w.tick(20.25, 1);
  expect(w.take()).toEqual([[0, 0.75], [20, 20.25]]);
  // The next report goes on where the last one ended.
  w.tick(20.5, 1);
  expect(w.take()).toEqual([[20.25, 20.5]]);
  // Without a seek event a big step still counts as a jump, unless the video runs faster.
  w.tick(30, 1);
  w.tick(32.5, 2);
  expect(w.take()).toEqual([[30, 32.5]]);
});

it("writes places in a video like a clock", () => {
  expect([0, 9.9, 187, 3725].map(clock)).toEqual(["0:00", "0:09", "3:07", "1:02:05"]);
});

it("sends a quiz only when every question has an answer, and never shows answers it was not given", async () => {
  const asked = [
    { id: "q1", kind: "single", prompt: "Which valve?", choices: [{ id: "a", text: "V-7" }, { id: "b", text: "V-8" }] },
    { id: "q2", kind: "number", prompt: "How many bar?", choices: [] },
  ];
  const quiz = { attempts_used: 0, attempts_allowed: 2, pass_percent: 70, questions: 2, attempt_id: null, asked: [] };
  const seen = serve({
    ...step({ quiz }),
    [`POST ${AT}/quiz`]: () => [200, { ...quiz, attempt_id: "t1", asked }],
    [`POST ${AT}/quiz/answers`]: () => [200, { passed: false, score: 0.6999, attempts_left: 1, results: [] }],
  });
  const user = open("/learn/c1/s1");
  await user.click(await screen.findByRole("button", { name: "Start the questions" }));
  await user.click(await screen.findByLabelText("V-7"));
  await user.click(screen.getByRole("button", { name: "Send answers" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Answer every question first.");
  await user.type(screen.getByLabelText("Type a number"), "2,5");
  await user.click(screen.getByRole("button", { name: "Send answers" }));
  // Rounded down: 69.99 % is not shown as the 70 % that would pass.
  expect(await screen.findByRole("alert")).toHaveTextContent("You got 69%. You need 70% to pass.");
  const sent = seen.find((r) => r.url.endsWith("/quiz/answers"));
  expect(await sent?.json()).toEqual({ answers: [{ question_id: "q1", choices: ["a"] }, { question_id: "q2", number: 2.5 }] });
  expect(screen.queryByText("Right answer")).not.toBeInTheDocument();
  expect(screen.getByText("Attempts left: 1")).toBeInTheDocument();
});

it("believes a package only from its own origin and frame, and asks the service what is done", async () => {
  let done = false;
  const seen = serve({
    ...step({ kind: "package", package: [] }),
    [`POST ${AT}/launch`]: () => [201, { id: "l1", url: "https://p1.content.test/open?code=x" }],
    "POST /api/launches/l1/beat": () => [200, { done }],
  });
  const beats = () => seen.filter((r) => r.url.endsWith("/beat")).length;
  const user = open("/learn/c1/s1");
  await user.click(await screen.findByRole("button", { name: "Open the lesson" }));
  const frame = await screen.findByTitle<HTMLIFrameElement>("Interactive lesson");
  expect(frame.getAttribute("sandbox")).not.toContain("top-navigation");
  const say = (origin: string, swift: string, source: Window | null) => {
    fireEvent(window, new MessageEvent("message", { origin, data: { swift }, source }));
  };
  act(() => {
    say("https://evil.test", "saved", frame.contentWindow);
    say("https://p1.content.test", "saved", window);
    say("https://p1.content.test", "<b>saved</b>", frame.contentWindow);
  });
  expect(beats()).toBe(0);
  act(() => say("https://p1.content.test", "offline", frame.contentWindow));
  expect(await screen.findByRole("alert")).toHaveTextContent("not saved yet");
  done = true;
  act(() => say("https://p1.content.test", "saved", frame.contentWindow));
  await waitFor(() => expect(beats()).toBe(1));
  await waitFor(() => expect(seen.filter((r) => r.method === "GET" && r.url.endsWith("/steps/s1"))).toHaveLength(2));
});

it("hides learning from Swift staff who work in a client", async () => {
  serve({ "GET /api/me": () => [200, { ...ME, working_in: "acme" }], "GET /api/org": () => [200, CLIENT] });
  open("/");
  expect(await screen.findByText("Working in a client")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Learning" })).not.toBeInTheDocument();
});
