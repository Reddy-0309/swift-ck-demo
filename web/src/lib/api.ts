import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Me = Schemas["MeOut"];
export type Person = Schemas["UserOut"];
export type Org = Schemas["OrgOut"];

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly reference: string,
    readonly fields: string[] = [],
  ) {
    super(message);
  }
}

/** The access token lives here and nowhere else. Closing or reloading the tab forgets it. */
let token = "";
let org = "";
let onEnded: () => void = () => undefined;
let onMoved: () => void = () => undefined;

export const session = {
  use(accessToken: string) {
    token = accessToken;
  },
  /** Every request names the client it is meant for, so a stale tab cannot write to another one. */
  actIn(orgId: string) {
    org = orgId;
  },
  whenEnded(callback: () => void) {
    onEnded = callback;
  },
  /** Another tab opened a different client, and the service refused this request because of it. */
  whenMoved(callback: () => void) {
    onMoved = callback;
  },
  clear() {
    token = "";
    org = "";
  },
};

let refreshing: Promise<boolean> | null = null;

/** Exchange the refresh cookie for a new access token. Parallel callers share one request. */
export function refresh(): Promise<boolean> {
  refreshing ??= fetch("/api/auth/refresh", { method: "POST" })
    .then(async (r) => {
      if (r.ok) {
        token = ((await r.json()) as Schemas["TokenOut"]).access_token;
        return true;
      }
      // Being offline or limited is not the same as being signed out.
      if (r.status !== 401) throw new ApiError("unavailable", "The service is not answering", r.status, "");
      token = "";
      return false;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

/** A request as the signed-in person. For what the typed client cannot fetch, such as playlists. */
export async function send(request: Request): Promise<Response> {
  const attempt = () => {
    const headers = new Headers(request.headers);
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (org && !headers.has("X-Home")) headers.set("X-Org", org);
    headers.delete("X-Home");
    return fetch(new Request(request.clone(), { headers }));
  };
  const response = await attempt();
  if (response.status !== 401 || !token || request.url.includes("/api/auth/")) return response;
  if (await refresh()) return attempt();
  onEnded();
  return response;
}

const client = createClient<paths>({ baseUrl: globalThis.location.origin, fetch: send });

/** Requests about the signed-in person's own account, whichever client they have open. */
export const HOME = { headers: { "X-Home": "1" } } as const;

interface Reply<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

async function unwrap<T>(pending: Promise<Reply<T>>): Promise<T> {
  let reply: Reply<T>;
  try {
    reply = await pending;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError("offline", "No connection", 0, "");
  }
  if (reply.response.ok) return reply.data as T;
  const problem = reply.error as Partial<Schemas["Problem"]> | undefined;
  if (problem?.code === "organisation_changed") onMoved();
  throw new ApiError(
    problem?.code ?? "unavailable",
    problem?.message ?? "The service is not answering",
    reply.response.status,
    problem?.correlation_id ?? "",
    problem?.fields,
  );
}

export { client, unwrap };
