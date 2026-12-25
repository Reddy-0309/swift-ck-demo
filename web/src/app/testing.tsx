import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { vi } from "vitest";
import type { Language } from "@/lib/i18n";
import { Providers } from "./Providers";
import { routes } from "./routes";

export type Handler = (request: Request) => [number, unknown] | Promise<[number, unknown]>;

export const ORG = {
  id: "swift", kind: "swift", name: "Swift", region: "ap-south-1", timezone: "Asia/Kolkata", default_language: "en",
  active: true, brand_colour: "#1F4E79", mfa_roles: [], single_session: false, synthetic: true,
  available_roles: ["admin", "sme"], row_version: 1,
};
export const ME = {
  id: "u1", display_name: "Priya", login_id: "priya", language: "en", roles: ["admin"], is_swift: true,
  capabilities: ["user.manage", "org.manage", "audit.view"], mfa_enrolled: true, mfa_required: true, mfa_due_at: null as string | null, has_password: true, org: ORG,
  working_in: null as string | null,
};
/** The look of a client that has set nothing. */
export const PORTAL = {
  known: true, name: "Swift", default_language: "en", brand_colour: "#1F4E79", accent_colour: "#1F4E79", logo_url: null as string | null,
  words: {} as Record<string, { heading: string; welcome: string; help: string }>, sso: false,
};
export const TOKEN = { access_token: "secret-access-token", expires_in: 900, recovery_codes: [] };
export const problem = (code: string, message = code) => ({ code, message, correlation_id: "ref-12345", fields: [] });

/** A stand-in for the service, keyed by "METHOD /path". Returns the requests it received. */
export function serve(handlers: Record<string, Handler>): Request[] {
  const seen: Request[] = [];
  const defaults: Record<string, Handler> = {
    "POST /api/auth/refresh": () => [200, TOKEN],
    "GET /api/me": () => [200, ME],
    "GET /api/portal": () => [200, PORTAL],
    "GET /api/portal-at": () => [200, { org: null, portal: null }],
  };
  vi.stubGlobal("fetch", async (input: RequestInfo, init?: RequestInit) => {
    const request = new Request(typeof input === "string" ? `https://app.test${input}` : input, init);
    seen.push(request.clone());
    const name = `${request.method} ${new URL(request.url).pathname}`;
    const handler = handlers[name] ?? defaults[name];
    const [status, body] = handler ? await handler(request) : [404, problem("not_found", `No handler for ${name}`)];
    return new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });
  });
  return seen;
}

export function open(path: string, language: Language = "en") {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers language={language}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return userEvent.setup();
}
