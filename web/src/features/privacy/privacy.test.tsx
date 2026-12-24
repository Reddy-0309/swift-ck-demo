import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, serve, type Handler } from "@/app/testing";

const CLIENT = { ...ORG, id: "retail", name: "Retail", kind: "client" };
const who = (...capabilities: string[]): Record<string, Handler> => ({
  "GET /api/me": () => [200, { ...ME, org: CLIENT, is_swift: false, capabilities }],
  "GET /api/org": () => [200, CLIENT],
});
const REQUEST = {
  id: "r1", user_id: "u1", name: "Tunga", kind: "erasure", state: "open", note: "Please", reason: "", created_at: "2026-01-01T08:00:00Z",
  answer_by: "2026-01-31", finished_at: null, ready: false, expires_at: null, may_decide: true, may_download: false,
};

it("shows a late request and sends a refusal with its reason", async () => {
  let sent: unknown;
  serve({
    ...who("privacy.request"),
    "GET /api/privacy/requests": () => [200, [REQUEST, { ...REQUEST, id: "r2", name: "", state: "open", may_decide: false }]],
    "POST /api/privacy/requests/r1/answer": async (r) => {
      sent = await r.json();
      return [204, null];
    },
  });
  const user = open("/privacy");
  expect(await screen.findAllByText("Late")).toHaveLength(2);
  expect(screen.getByText("Another person decides")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Legal holds" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Answer Tunga" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByLabelText("Refuse"));
  await user.type(dialog.getByLabelText("Message to the person"), "Safety records");
  await user.click(dialog.getByRole("button", { name: "Send the answer" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sent).toEqual({ agree: false, reason: "Safety records" });
});

it("does not offer to record consent before there is a text", async () => {
  serve({
    ...who("privacy.request"),
    "GET /api/privacy/minors": () => [200, [{ user_id: "u1", name: "Dev", status: "invited", version: null, method: null, given_at: null }]],
    "GET /api/privacy/notices": () => [200, []],
  });
  open("/privacy?view=minors");
  expect(await screen.findByText("First publish the text that parents agree to, below.")).toBeInTheDocument();
  expect(await screen.findByText("Missing")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Record consent for Dev" })).not.toBeInTheDocument();
});
