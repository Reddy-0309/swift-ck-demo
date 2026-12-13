// Thin client for the Swift Knowledge API. The base URL comes from VITE_API_URL at build time
// (the hosted API) and falls back to same-origin /api (the dev proxy).

const BASE = ((import.meta.env.VITE_API_URL as string | undefined) ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message);
  }
}

interface Auth {
  token: string | null;
  org: string | null;
  onExpired: (() => void) | null;
}
const auth: Auth = { token: null, org: null, onExpired: null };

export function configureAuth(next: Partial<Auth>): void {
  Object.assign(auth, next);
}

function messageFrom(body: unknown, status: number): string {
  if (body && typeof body === "object") {
    const b = body as { detail?: unknown; message?: unknown; error?: unknown };
    const d = b.detail ?? b.message ?? b.error;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d
        .map((x: { loc?: unknown[]; msg?: string }) => `${(x.loc ?? []).filter((p) => p !== "body").join(".")}: ${x.msg ?? "invalid"}`)
        .join("; ");
    }
  }
  return status >= 500 ? "The server hit a problem. Try again in a moment." : `Request failed (${status})`;
}

function headers(extra?: Record<string, string>): Record<string, string> {
  const h: Record<string, string> = { ...extra };
  if (auth.token) h.Authorization = `Bearer ${auth.token}`;
  if (auth.org) h["X-Org"] = auth.org;
  return h;
}

async function parse(res: Response): Promise<unknown> {
  const type = res.headers.get("content-type") ?? "";
  return type.includes("json") ? res.json() : res.text();
}

export async function request<T>(method: string, path: string, body?: unknown, opts: { form?: FormData; noAuth?: boolean } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/api${path}`, {
      method,
      headers: opts.noAuth ? {} : headers(opts.form ? undefined : body !== undefined ? { "Content-Type": "application/json" } : undefined),
      body: opts.form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw new ApiError("Cannot reach the server. Check your connection and try again.", 0);
  }
  const data = await parse(res);
  if (!res.ok) {
    if (res.status === 401 && !opts.noAuth && auth.token) auth.onExpired?.();
    throw new ApiError(messageFrom(data, res.status), res.status, data);
  }
  return data as T;
}

/** Address of an API path, for places that cannot use fetch (an iframe or a link). */
export function apiUrl(path: string): string {
  return `${BASE}${path.startsWith("/api") ? path : `/api${path}`}`;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body ?? {}),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body ?? {}),
  del: <T>(path: string) => request<T>("DELETE", path),
  upload: <T>(path: string, form: FormData) => request<T>("POST", path, undefined, { form }),
};

/** Send raw bytes (one piece of a large upload). Throws the response status so callers can decide whether to retry. */
export async function putBytes(path: string, body: Blob): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/api${path}`, { method: "PUT", headers: headers({ "Content-Type": "application/octet-stream" }), body });
  } catch {
    throw new ApiError("The connection dropped", 0);
  }
  if (!res.ok) throw new ApiError(messageFrom(await parse(res).catch(() => null), res.status), res.status);
}

/** Fetch a protected file (media, package, source) as a blob URL the browser can show or save. */
export async function fetchBlob(path: string): Promise<{ url: string; blob: Blob }> {
  const res = await fetch(`${BASE}${path.startsWith("/api") ? path : `/api${path}`}`, { headers: headers() });
  if (!res.ok) throw new ApiError(`Could not load file (${res.status})`, res.status);
  const blob = await res.blob();
  return { url: URL.createObjectURL(blob), blob };
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const { url } = await fetchBlob(path);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
