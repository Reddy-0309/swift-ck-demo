import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { ME, open, ORG, problem, serve } from "@/app/testing";

const CLIENT = { ...ORG, id: "acme", kind: "client", name: "Acme" };
const STAFF = { ...ME, org: CLIENT, is_swift: false, roles: ["client_admin"], capabilities: ["enrolment.manage", "course.manage"] };
const LEARNER = { ...ME, org: CLIENT, is_swift: false, roles: ["worker"], capabilities: ["course.learn"] };
const ROW = {
  id: "x1", label: "ACME-2027-000001", holder: "Asha Rao", login_id: "w.asha", title: "Forklifts", state: "valid", issued_at: "2027-01-12T04:30:00Z",
  expires_on: "2028-01-12", revoked_for: null,
};

it("shows a stranger the state in words, for a signed-out visitor and for a wrong code", async () => {
  const seen = serve({
    "GET /api/verify/acme.ABC": () => [
      200,
      { label: ROW.label, state: "revoked", holder: "Asha R.", title: "Forklifts", language: "en", organisation: "Acme", issued_on: "2027-01-12", expires_on: null },
    ],
    "GET /api/verify/acme.WRONG": () => [404, problem("certificate_not_found")],
  });
  open("/verify/acme.ABC");
  expect(await screen.findByText("Withdrawn")).toBeVisible();
  expect(screen.getByText("Asha R.")).toBeVisible();
  expect(screen.queryByText("Valid until")).toBeNull();
  open("/verify/acme.WRONG");
  expect(await screen.findByText(/There is no certificate with this code/)).toBeVisible();
  // The page asks for the certificate only. It works without an account.
  expect(seen.filter((r) => r.url.includes("/verify/"))).toHaveLength(2);
});

it("withdraws a certificate only with a reason", async () => {
  const seen = serve({
    "GET /api/me": () => [200, STAFF],
    "GET /api/certificates": () => [200, { items: [ROW], total: 1 }],
    "POST /api/certificates/x1/revoke": () => [204, null],
  });
  const user = open("/awards");
  await user.click(await screen.findByRole("button", { name: `Withdraw certificate ${ROW.label}` }));
  const dialog = within(await screen.findByRole("dialog"));
  await user.click(dialog.getByRole("button", { name: "Withdraw" }));
  expect(seen.some((r) => r.url.endsWith("/revoke"))).toBe(false);
  await user.selectOptions(dialog.getByLabelText("Reason"), "It was issued by mistake");
  await user.click(dialog.getByRole("button", { name: "Withdraw" }));
  await waitFor(() => expect(seen.some((r) => r.url.endsWith("/revoke"))).toBe(true));
  expect(await seen.find((r) => r.url.endsWith("/revoke"))?.json()).toEqual({ reason: "error" });
});

it("says in words who is below the level their work needs", async () => {
  const skill = { id: "k1", name: "Driving", description: "", needs: [{ work_role: "driver", level: 3 }], row_version: 1 };
  serve({
    "GET /api/me": () => [200, STAFF],
    "GET /api/skill-matrix": () => [
      200,
      { skills: [skill], more: false, rows: [{ user_id: "p1", name: "Asha", work_role: "driver", cells: [{ skill_id: "k1", needed: 3, held: 1, lapses_on: null, lapsed: false }] }] },
    ],
  });
  open("/awards?view=matrix");
  expect(await screen.findByText("Basic")).toBeVisible();
  expect(screen.getByText("needs Expert")).toBeVisible();
});

it("prints the certificate in the language of the course", async () => {
  serve({
    "GET /api/me": () => [200, LEARNER],
    "GET /api/learn/certificates": () => [
      200,
      [{ ...ROW, course_id: "c1", language: "hi", organisation: "Acme", brand_colour: "#1F4E79", verify_url: "https://app.test/verify/acme.ABC" }],
    ],
  });
  open("/learn/certificates/x1");
  expect(await screen.findByText("Asha Rao")).toBeVisible();
  expect(screen.getByText("ने यह कोर्स पूरा किया है")).toBeVisible();
  expect(screen.getByRole("button", { name: "Print or save as PDF" })).toBeEnabled();
});
