import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "retail", name: "Retail", kind: "client" };
const WORKER = { ...ME, org: CLIENT, is_swift: false, roles: ["worker"], capabilities: ["knowledge.query"] };
const item = (key: string, title: string, more: object = {}) => ({
  key, title, title_language: "en", risk: "HIGH", languages: ["en"], task_ids: [], situation_codes: [], equipment_models: [], asset_ids: [], ...more,
});
const none = {
  contract_version: "1.0", request_id: "r", outcome: "abstain", reason: null, reason_detail: null, title: null, content: null,
  available_languages: null, required_context: null, media_refs: null, escalation_route: null, source_citation: null,
};
const answer = (title: string, text: string) => ({
  ...none, outcome: "answer", title, escalation_route: "Channel 4",
  content: [{ id: "1", type: "step", order: 0, text }, { id: "2", type: "warning", order: 1, text: "Hot surface." }, { id: "3", type: "note", order: 2, text: "Log it." }],
  source_citation: { document_key: "SOP-1", revision: 2, section: "Pumps", source_document_id: "s", title: "S", span_start: null, span_end: null },
});
const base: Record<string, Handler> = {
  "GET /api/me": () => [200, WORKER],
  "GET /api/org": () => [200, CLIENT],
  "GET /api/knowledge/guides": () => [200, [
    item("a.spill", "Clean a spill", { task_ids: ["T-SPILL"] }),
    item("a.pump", "Start the pump", { equipment_models: ["P-7"] }),
  ]],
};

it("reaches a guide by equipment, and offers other languages without choosing one", async () => {
  const seen = serve({
    ...base,
    "GET /api/me": () => [200, { ...WORKER, language: "hi" }],
    "GET /api/knowledge/guides/a.pump": (r) =>
      new URL(r.url).searchParams.get("language") === "en"
        ? [200, answer("Start the pump", "Open valve V-7.")]
        : [200, { ...none, reason: "LANGUAGE_NOT_APPROVED", available_languages: ["en"] }],
  });
  const user = open("/field");
  await user.click(await screen.findByRole("button", { name: "उपकरण" }));
  expect(screen.queryByText("Clean a spill")).not.toBeInTheDocument();
  const group = screen.getByRole("region", { name: "P-7" });
  await user.click(within(group).getByRole("link", { name: /Start the pump/ }));

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("इस भाषा में स्वीकृत पाठ नहीं है");
  expect(alert).toHaveTextContent("अंदाज़ा न लगाएँ");
  expect(screen.queryByText("Open valve V-7.")).not.toBeInTheDocument();
  await user.click(within(alert).getByRole("button", { name: "English" }));
  expect(await screen.findByText("Open valve V-7.")).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("Warning");
  expect(screen.getByText("Note")).toHaveAttribute("lang", "en");
  expect(screen.getByText("SOP-1").parentElement).toHaveTextContent("SOP-1, संस्करण 2, Pumps");
  expect(screen.getByText("Channel 4")).toBeInTheDocument();
  expect(seen.filter((r) => r.url.includes("/knowledge/guides/a.pump")).map((r) => new URL(r.url).searchParams.get("language"))).toEqual(["hi", "en"]);
});

it("says what to do when nothing fits, and keeps the question out of the address", async () => {
  const bodies: { query: string; tenant_id: string; language: string }[] = [];
  serve({
    ...base,
    "POST /api/knowledge/resolve": async (r) => {
      bodies.push((await r.json()) as (typeof bodies)[number]);
      return [200, { ...none, reason: "NO_APPROVED_MATCH", reason_detail: "no_confident_match" }];
    },
  });
  const user = open("/field");
  await user.type(await screen.findByLabelText("What do you need to do?"), "repair the lift{Enter}");
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("There is no approved guide for this.");
  expect(alert).toHaveTextContent("Ask your supervisor");
  expect(alert).toHaveTextContent("saved without your name");
  expect(bodies).toMatchObject([{ query: "repair the lift", tenant_id: "retail", language: "en" }]);
  await user.selectOptions(await screen.findByLabelText("Language of the guides"), "kn");
  await waitFor(() => expect(bodies).toHaveLength(2));
  expect(bodies[1]).toMatchObject({ query: "repair the lift", language: "kn" });
});

it("turns bright light mode off again when the person leaves", async () => {
  serve(base);
  const user = open("/field");
  const toggle = await screen.findByRole("button", { name: "Bright light mode" });
  await user.click(toggle);
  expect(toggle).toHaveAttribute("aria-pressed", "true");
  expect(document.documentElement).toHaveAttribute("data-outdoor");
  await user.click(screen.getByRole("link", { name: "Start" }));
  await waitFor(() => expect(document.documentElement).not.toHaveAttribute("data-outdoor"));
});
