import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "retail", name: "Retail", kind: "client" };
const who = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, org: CLIENT, is_swift: false, capabilities }],
  "GET /api/org": () => [200, CLIENT],
});
const START = {
  id: "a1", scenario_id: "s1", title: "مضخة", language: "ar", situation: "توقفت المضخة P-7.", mode: "assisted", state: "open", said: [],
  scene: { text: "المصباح أحمر.", choices: [{ key: "a", text: "أوقف" }, { key: "b", text: "تابع" }], has_hint: true, hint: null }, result: null,
};
const cited = { rule: "r1", guide: "sop.pump", guide_title: "Pump", text: "لا تتجاوز القفل.", reason: null, changed: false };

it("sends each choice with its place, and explains the result with approved words", async () => {
  const sent: unknown[] = [];
  serve({
    ...who("practice.attempt"),
    "GET /api/practice/attempts/a1": () => [200, START],
    "POST /api/practice/attempts/a1/choice": async (r) => {
      sent.push(await r.json());
      return [200, {
        ...START, state: "finished", scene: null, said: [{ scene: "المصباح أحمر.", choice: "تابع", feedback: "خطر" }],
        result: {
          score: 0, passed: false, pass_mark: 100,
          rules: [
            { text: "أبق القفل", critical: true, state: "broken", by: 1, guidance: cited },
            { text: "اتصل", critical: false, state: "missed", by: null, guidance: { ...cited, guide: null, guide_title: null, text: null, reason: "withdrawn" } },
          ],
        },
      }];
    },
  });
  const user = open("/practice/a1");
  const choice = await screen.findByRole("button", { name: "تابع" });
  expect(within(choice).getByText("تابع")).toHaveAttribute("dir", "rtl");
  await user.click(choice);
  await waitFor(() => expect(sent).toEqual([{ choice: "b", after: 0 }]));
  expect(await screen.findByText("You did the opposite. Decided by choice 1.")).toBeInTheDocument();
  expect(screen.getByText("لا تتجاوز القفل.")).toHaveAttribute("lang", "ar");
  expect(screen.getByText(/no longer in effect/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Pump" })).toHaveAttribute("href", "/field/sop.pump");
});

it("does not start practice that is paused", async () => {
  const mode = { attempts: 0, best: null, passed: false };
  serve({
    ...who("practice.attempt"),
    "GET /api/practice": () => [200, [{ id: "s1", title: "Pump", language: "en", situation: "It stopped.", paused: true, unseen: true, assisted: mode, independent: mode }]],
  });
  open("/practice");
  expect(await screen.findByText(/Closed for now/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /With help/ })).not.toBeInTheDocument();
});

it("says why a course is not ready", async () => {
  const guide = { id: "g", key: "k", title: "Pump restart", live: false, languages: [] };
  serve({
    ...who("course.manage"),
    "GET /api/readiness": () => [200, {
      paths: [],
      courses: [{ id: "c", title: "Pumps", status: "gap", published: true, guides: [guide], scenarios: [{ id: "s", title: "Pump trouble", paused: true }] }],
    }],
  });
  open("/readiness");
  expect(await screen.findByText("Not in effect: Pump restart")).toBeInTheDocument();
  expect(screen.getByText("Practice paused: Pump trouble")).toBeInTheDocument();
});

const VERSION = {
  id: "v1", number: 1, state: "draft", title: "Pump", language: "en", note: "", content_hash: "h", citations: [], editors: ["A"], approved_by: null,
  published_at: null, actions: ["edit", "submit"], row_version: 3, problems: [{ code: "few_choices", at: "s1" }],
  body: {
    situation: "x", pass_mark: 100, start: "s1", independent_start: null,
    rules: [{ key: "r1", text: "Stop", critical: true, guide_id: null, block_key: null }],
    scenes: [{ key: "s1", text: "Lamp", hint: "", choices: [{ key: "c1", text: "Go", feedback: "y", next: null, meets: ["r1"], breaks: [] }] }],
  },
};

it("removes a rule from every choice, and says where a problem is", async () => {
  const sent: { body: typeof VERSION.body; row_version: number }[] = [];
  serve({
    ...who("scenario.manage"),
    "GET /api/scenarios/s": () => [200, { id: "s", code: "P", open: VERSION, live: null, paused: false, may_start_draft: false }],
    "GET /api/scenario-guides": () => [200, []],
    "PUT /api/scenario-versions/v1": async (r) => {
      sent.push((await r.json()) as (typeof sent)[number]);
      return [204, null];
    },
  });
  const user = open("/scenarios/s");
  expect(await screen.findByText(/Scene 1: Offer at least two choices/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send for review" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Remove Rule 1" }));
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]?.body.rules).toEqual([]);
  expect(sent[0]?.body.scenes[0]?.choices[0]?.meets).toEqual([]);
  expect(sent[0]?.row_version).toBe(3);
});
