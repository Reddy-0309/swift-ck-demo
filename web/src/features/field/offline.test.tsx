import { IDBFactory } from "fake-indexeddb";
import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ME, open, ORG, problem, serve, type Handler } from "@/app/testing";
import { vault } from "@/lib/vault";
import { forget, keepTime, load, lockOf, sync, tick, type Copy } from "./copy";

const HOUR = 3_600_000;
const START = Date.parse("2026-12-24T06:00:00Z");
const WORKER = { ...ME, id: "w1", display_name: "Kiran", roles: ["worker"], is_swift: false, capabilities: ["knowledge.query"], org: { ...ORG, id: "retail", kind: "client", name: "Suvarna" } };

const guide = (key: string, more: object = {}) => ({ key, version_id: `${key}-v1`, stamp: `${key}-1`, title: `Guide ${key}`, risk: "HIGH", hours: 72, ...more });
const lesson = { course_id: "c1", step_id: "s1", course: "Safety", title: "Ladders", language: "en", done: false, hours: 336 };
const reply = (key: string, text = `Words of ${key}`) => ({
  contract_version: "1.0", request_id: "r", outcome: "answer", title: `Guide ${key}`, risk_class: "HIGH", escalation_route: "Shift supervisor, ext. 12",
  content: [{ id: "b1", type: "step", order: 0, text }],
});

/** The service, with everything that a phone asks of it. ``down`` cuts the connection. */
function service() {
  const world = {
    down: false,
    guides: [guide("A"), guide("B", { risk: "LOW", hours: 336 })],
    lessons: [lesson],
    words: {} as Record<string, string>,
    calls: [] as string[],
    finished: [] as { held: string[]; events: { kind: string; seconds_ago: number }[] }[],
    failTexts: false,
    more: {} as Record<string, Handler>,
  };
  const plan = () => ({ server_time: new Date().toISOString(), language: "en", guides: world.guides, lessons: world.lessons, restricted: 1, other_language: 0 });
  const handlers: Record<string, Handler> = {
    "GET /api/me": () => [200, WORKER],
    "GET /api/field/copy": () => [200, { synced_at: null }],
    "DELETE /api/field/copy": () => [204, null],
    "POST /api/auth/logout": () => [204, null],
    "GET /api/knowledge/guides": () => [200, []],
    "POST /api/field/sync": async (r) => {
      world.calls.push(`sync ${((await r.json()) as { held: string[] }).held.join()}`);
      return [200, plan()];
    },
    "POST /api/field/guides": async (r) => {
      // What is stored at the moment when new texts are asked for.
      world.calls.push(`texts, ${(await vault.ids("texts")).length} stored`);
      if (world.failTexts) throw new TypeError("Failed to fetch");
      const { keys } = (await r.json()) as { keys: string[] };
      return [200, world.guides.filter((g) => keys.includes(g.key)).map((g) => ({ ...g, answer: reply(g.key, world.words[g.key]) }))];
    },
    "POST /api/field/lessons": () => [200, [{ course_id: "c1", step_id: "s1", parts: [{ type: "text", text: "Hold on with both hands", items: [], image: null }] }]],
    "POST /api/field/finish": async (r) => {
      world.finished.push((await r.json()) as (typeof world.finished)[number]);
      return [200, { refused: [] }];
    },
  };
  serve(new Proxy(handlers, {
    get: (all, name: string) => {
      if (world.down) return () => { throw new TypeError("Failed to fetch"); };
      return world.more[name] ?? all[name];
    },
  }));
  return world;
}

/** A worker who has kept a copy and closed the app. */
async function kept() {
  const world = service();
  const user = open("/field");
  await user.click(await screen.findByRole("button", { name: "Keep on this phone" }));
  await screen.findByText(/2 guides and 1 lessons/);
  await waitFor(() => expect(world.finished).toHaveLength(1));
  document.body.innerHTML = "";
  world.calls = [];
  world.finished = [];
  return world;
}

beforeEach(async () => {
  vi.stubGlobal("indexedDB", new IDBFactory());
  vi.stubGlobal("isSecureContext", true);
  vi.useFakeTimers({ toFake: ["Date"], now: START });
  await forget();
  return () => vi.useRealTimers();
});

describe("time", () => {
  const copy = { deviceTime: 0, seen: 0, turnedBack: false } as Copy;
  it("locks each risk at its own limit", () => {
    expect(lockOf(tick(copy, 72 * HOUR), { hours: 72 })).toBeNull();
    expect(lockOf(tick(copy, 72 * HOUR + 1), { hours: 72 })).toBe("age");
    expect(lockOf(tick(copy, 72 * HOUR + 1), { hours: 168 })).toBeNull();
  });
  it("does not trust a clock that went back, not even after it is right again", () => {
    const later = tick(copy, 80 * HOUR);
    const back = tick(later, 1 * HOUR);
    expect(lockOf(back, { hours: 336 })).toBe("clock");
    expect(lockOf(tick(back, 81 * HOUR), { hours: 336 })).toBe("clock");
  });
  it("accepts the small corrections that phones make", () => {
    const later = tick(copy, 80 * HOUR);
    expect(tick(later, 80 * HOUR - 60_000)).toEqual(later);
  });
});

it("stores nothing readable, and nothing at all for people who did not ask", async () => {
  service();
  open("/field");
  await screen.findByRole("button", { name: "Keep on this phone" });
  expect(await vault.ids("meta")).toEqual([]);
  document.body.innerHTML = "";
  await kept();
  const db = await new Promise<IDBDatabase>((resolve) => {
    const r = indexedDB.open("swift-field");
    r.onsuccess = () => resolve(r.result);
  });
  const all = (store: string) =>
    new Promise<unknown[]>((resolve) => {
      const r = db.transaction(store).objectStore(store).getAll();
      r.onsuccess = () => resolve(r.result);
    });
  const [key] = (await all("meta")).filter((x) => x instanceof CryptoKey);
  expect(key?.extractable).toBe(false);
  const sealed = (await all("texts")) as { data: ArrayBuffer }[];
  expect(sealed).toHaveLength(3);
  for (const s of sealed) expect(new TextDecoder().decode(s.data)).not.toMatch(/Words|hands/);
  db.close();
});

it("opens without a connection, shows a guide and its age, and reports it later", async () => {
  const world = await kept();
  world.down = true;
  vi.setSystemTime(START + 3 * HOUR);
  const user = open("/field");
  expect(await screen.findByText(/checked 3 hours ago/)).toBeInTheDocument();
  await user.click(screen.getByRole("link", { name: "Guide A" }));
  expect(await screen.findByText("Words of A")).toBeInTheDocument();
  await waitFor(async () => expect(await vault.ids("queue")).toHaveLength(1));
  world.down = false;
  vi.setSystemTime(START + 5 * HOUR);
  await sync();
  expect(world.finished[0]?.events).toMatchObject([{ kind: "guide", version_id: "A-v1", language: "en", seconds_ago: 7200 }]);
  expect(await vault.ids("queue")).toEqual([]);
});

it("locks an old guide but keeps the person to ask", async () => {
  const world = await kept();
  world.down = true;
  vi.setSystemTime(START + 73 * HOUR);
  open("/field/A");
  expect(await screen.findByText(/too old to be safe/)).toBeInTheDocument();
  expect(screen.getByText("Shift supervisor, ext. 12")).toBeInTheDocument();
  expect(screen.queryByText("Words of A")).not.toBeInTheDocument();
  document.body.innerHTML = "";
  open("/field/B"); // LOW: 14 days
  expect(await screen.findByText("Words of B")).toBeInTheDocument();
});

it("locks everything when the clock was turned back", async () => {
  const world = await kept();
  world.down = true;
  vi.setSystemTime(START + 71 * HOUR);
  await keepTime();
  vi.setSystemTime(START + HOUR);
  open("/field/B");
  expect(await screen.findByText(/clock of this phone went back/)).toBeInTheDocument();
  expect(screen.queryByText("Words of B")).not.toBeInTheDocument();
  world.down = false;
  await sync();
  expect(await screen.findByText("Words of B")).toBeInTheDocument();
});

it("removes a withdrawn guide before it asks for new ones", async () => {
  const world = await kept();
  world.guides = [guide("B", { stamp: "B-2", risk: "LOW", hours: 336 }), guide("C")];
  world.words = { B: "Better words" };
  await sync();
  // One lesson is left: A was withdrawn and B has other words, so both went first.
  expect(world.calls).toEqual(["sync A-v1,B-v1", "texts, 1 stored"]);
  expect((await load())?.guides.map((g) => g.key)).toEqual(["B", "C"]);
  expect(world.finished[0]?.held).toEqual(["B-v1", "C-v1"]);
});

it("still removes a withdrawn guide when the connection drops half way, and goes on later", async () => {
  const world = await kept();
  world.guides = [guide("B", { risk: "LOW", hours: 336 }), guide("C")];
  world.failTexts = true;
  await sync();
  const half = await load();
  expect(half?.guides.map((g) => [g.key, g.record !== undefined])).toEqual([["B", true], ["C", false]]);
  world.failTexts = false;
  world.calls = [];
  await sync();
  expect(world.calls).toEqual(["sync B-v1", "texts, 2 stored"]);
  expect((await load())?.guides.every((g) => g.record)).toBe(true);
});

it("finishes a lesson offline and sends it once", async () => {
  const world = await kept();
  world.down = true;
  const user = open("/learn/c1/s1");
  expect(await screen.findByText("Hold on with both hands")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "I have read this" }));
  expect(await screen.findByText(/Saved on this phone/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "I have read this" })).not.toBeInTheDocument();
  world.down = false;
  await sync();
  await sync();
  expect(world.finished.map((f) => f.events.length)).toEqual([1, 0]);
});

it("deletes everything when somebody signs out without a connection, and tells the service later", async () => {
  const world = await kept();
  world.down = true;
  const user = open("/field");
  await user.click(await screen.findByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("region", { name: "Choose your language" })).toBeInTheDocument();
  expect(await vault.ids("meta")).toEqual(["left"]);
  expect(await vault.ids("texts")).toEqual([]);
  document.body.innerHTML = "";
  const left = vi.fn();
  world.more = { "POST /api/auth/logout": () => (left(), [204, null]), "POST /api/auth/refresh": () => [401, problem("signed_out")] };
  world.down = false;
  open("/field");
  await waitFor(() => expect(left).toHaveBeenCalledOnce());
});

it("deletes the copy when the session was ended by somebody else", async () => {
  const world = await kept();
  world.more = { "POST /api/auth/refresh": () => [401, problem("signed_out")] };
  open("/field");
  expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  expect(await vault.ids("texts")).toEqual([]);
});

it("deletes the copy of the person who used this phone before", async () => {
  const world = await kept();
  world.more = { "GET /api/me": () => [200, { ...WORKER, id: "w2" }] };
  open("/field");
  expect(await screen.findByRole("button", { name: "Keep on this phone" })).toBeInTheDocument();
  await waitFor(async () => expect(await vault.ids("texts")).toEqual([]));
});

it("says so when the browser has deleted the storage", async () => {
  const world = await kept();
  vi.stubGlobal("indexedDB", new IDBFactory());
  world.more = { "GET /api/field/copy": () => [200, { synced_at: "2026-12-24T06:00:00Z" }] };
  open("/field");
  expect(await screen.findByText(/Your browser deleted the guides/)).toBeInTheDocument();
});
