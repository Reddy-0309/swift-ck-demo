import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";

const staff = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, capabilities, working_in: "bank" }],
  "GET /api/org": () => [200, { ...ORG, id: "bank", name: "Bank", kind: "client" }],
});
const VOICE = {
  id: "v1", table: "Signs", language: "en", text: "Warning: wear gloves at gate D-14", state: "recorded", outdated: false, note: "", voice: "A. Speaker", synthetic: false,
  url: "/a.mp3", recorded_by: "Leela", checked_by: null, may_check: true, row_version: 2,
  listen_for: [{ kind: "words", text: "" }, { kind: "hazard", text: "" }, { kind: "code", text: "D-14" }],
};

it("accepts a recording only after every code, unit and warning was heard", async () => {
  const sent: unknown[] = [];
  serve({
    ...staff("language.approve"),
    "GET /api/voice-items": () => [200, [VOICE]],
    "PUT /api/voice-items/v1/check": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/localisation?view=voice");
  await user.click(await screen.findByRole("button", { name: /^Listen and check/ }));
  const form = screen.getByRole("dialog");
  const good = within(form).getByRole("button", { name: "Everything is right" });
  await user.click(within(form).getByLabelText("every word as printed"));
  await user.click(within(form).getByLabelText("the warning, clearly and in full"));
  expect(good).toBeDisabled();
  await user.click(within(form).getByLabelText("the code D-14"));
  await user.click(good);
  await waitFor(() => expect(sent).toEqual([{ ok: true, heard: ["words", "hazard", "code:D-14"], note: "", row_version: 2 }]));
});

it("does not offer the check to the person who recorded", async () => {
  serve({ ...staff("language.approve", "media.produce"), "GET /api/voice-items": () => [200, [{ ...VOICE, may_check: false }]] });
  open("/localisation?view=voice");
  expect(await screen.findByText("To check", { selector: "span" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Listen and check/ })).not.toBeInTheDocument();
});

it("shows what changed in the original, and writes Arabic from the right", async () => {
  const entry = {
    id: "e1", key: "a", context: "Sign", source: "Wear gloves at gate D-15", hazard: false, text: "ارتد القفازات عند D-14", state: "outdated", old_source: "Wear gloves at gate D-14",
    note: "", may_approve: false, row_version: 5, problems: [{ code: "values_changed", expected: ["D-15"], found: ["D-14"] }],
  };
  const sheet = {
    id: "t1", title: "Signs", kind: "manual", source_language: "en", language: "ar", course_id: null, video_id: null, complete: false, culture: [], strings: [entry],
  };
  const sent: unknown[] = [];
  serve({
    ...staff("language.draft"),
    "GET /api/string-tables/t1/ar": () => [200, sheet],
    "PUT /api/strings/e1/ar": async (r) => {
      sent.push(await r.json());
      return [204, null];
    },
  });
  const user = open("/localisation/t1/ar");
  const text = await screen.findByRole("textbox", { name: /Wear gloves/ });
  expect(text).toHaveAttribute("dir", "rtl");
  expect(text).toHaveAttribute("lang", "ar");
  expect(screen.getByText("Wear gloves at gate D-14").tagName).toBe("DEL");
  expect(screen.getByText("Codes", { exact: false, selector: "p" })).toBeInTheDocument();
  // It may still be right. Saying so is a decision of its own.
  await user.click(screen.getByRole("button", { name: "The translation is still right" }));
  await waitFor(() => expect(sent).toEqual([{ text: entry.text, row_version: 5 }]));
});
