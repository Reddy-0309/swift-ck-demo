/** The guides and lessons on this phone: what is allowed, how old it is, and how it is renewed. */
import { useSyncExternalStore } from "react";
import { ApiError, client, HOME, unwrap, type Me, type Schemas } from "@/lib/api";
import { vault, type Change } from "@/lib/vault";

type Plan = Schemas["FieldPlan"];
type Event = Schemas["OfflineEvent"];
export type KeptAnswer = Schemas["C2KnowledgeResponse"];
export type KeptParts = Schemas["LessonPart"][];

/** ``record`` is where its text lies. Without one, the text has not arrived yet. */
export type Guide = Plan["guides"][number] & { record?: string; contact?: string | null };
export type Lesson = Plan["lessons"][number] & { record?: string };

export interface Copy {
  userId: string;
  name: string;
  org: { id: string; name: string };
  uiLanguage: string;
  /** The language of the guides. */
  language: string;
  /** The service's clock at the last check, for people to read. */
  serverTime: string | null;
  /** This device's clock at the same moment, and the latest time it has shown since. */
  deviceTime: number;
  seen: number;
  turnedBack: boolean;
  guides: Guide[];
  lessons: Lesson[];
  restricted: number;
  otherLanguage: number;
  /** Lessons finished offline that the service could not count. */
  refused: number;
}

const HOUR = 3_600_000;
/** Phones correct their clock by a few seconds or minutes all the time. */
const CORRECTION = 5 * 60_000;
const BATCH = 20;

/** Count the time that has passed. A clock that went back can no longer be trusted. */
export function tick(copy: Copy, now: number): Copy {
  if (copy.turnedBack) return copy;
  if (now < copy.seen - CORRECTION) return { ...copy, turnedBack: true };
  return now > copy.seen ? { ...copy, seen: now } : copy;
}

export function lockOf(copy: Copy, item: { hours: number }): "clock" | "age" | null {
  if (copy.turnedBack) return "clock";
  return copy.seen - copy.deviceTime > item.hours * HOUR ? "age" : null;
}

// ------------------------------------------------------------------ what screens see

interface View {
  copy: Copy | null;
  syncing: { done: number; all: number } | null;
  error: unknown;
}
let view: View = { copy: null, syncing: null, error: null };
const listeners = new Set<() => void>();
const show = (change: Partial<View>) => {
  view = { ...view, ...change };
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => void listeners.delete(l);
};
export const useCopy = () => useSyncExternalStore(subscribe, () => view);

// ------------------------------------------------------------------ one change at a time

let last: Promise<unknown> = Promise.resolve();
function inTurn<T>(run: () => Promise<T>): Promise<T> {
  const next = last.then(run, run);
  last = next.catch(() => undefined);
  return next;
}

/** Read, change and save the copy. ``more`` is saved in the same step. Null: there is no copy (any more). */
function change(edit: (copy: Copy) => Copy, more: (copy: Copy) => Change[] = () => []): Promise<Copy | null> {
  return inTurn(async () => {
    const before = await vault.read<Copy>("meta", "copy");
    const next = before && edit(before);
    const saved = next && (await vault.write([{ store: "meta", id: "copy", value: next }, ...more(next)]));
    show({ copy: saved ? next : null });
    return saved ? next : null;
  });
}

export const supported = () => "indexedDB" in globalThis && globalThis.isSecureContext;

/** What is on this phone now. Records that the browser has deleted are marked as missing. */
export async function load(): Promise<Copy | null> {
  if (!supported()) return null;
  try {
    const there = new Set(await vault.ids("texts"));
    const present = <T extends { record?: string }>(x: T): T => {
      if (x.record === undefined || there.has(x.record)) return x;
      const rest = { ...x };
      delete rest.record;
      return rest;
    };
    return await change((c) => tick({ ...c, guides: c.guides.map(present), lessons: c.lessons.map(present) }, Date.now()));
  } catch {
    return null; // private windows may refuse storage, and a damaged copy is no copy
  }
}

export const keepTime = () => (view.copy ? change((c) => tick(c, Date.now())) : Promise.resolve(null));

/** The words, unless they are too old to show. The caller explains why. */
export async function open(item: Guide | Lesson): Promise<unknown> {
  const copy = await keepTime();
  return copy && item.record && !lockOf(copy, item) ? vault.read("texts", item.record) : undefined;
}

// ------------------------------------------------------------------ keeping and removing

/** The app itself. It is kept only next to a copy, so a shared computer holds nothing. */
async function keepApp(keep: boolean): Promise<void> {
  if (!import.meta.env.PROD || !("serviceWorker" in navigator)) return;
  if (keep) {
    await navigator.serviceWorker.register("/sw.js");
    await navigator.serviceWorker.ready;
    return;
  }
  for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister();
  for (const name of await caches.keys()) if (name.startsWith("swift-app-")) await caches.delete(name);
}

const SCRIPT: Record<string, [string, string]> = {
  kn: ["Kannada", "ಕ"], ta: ["Tamil", "க"], te: ["Telugu", "క"], hi: ["Devanagari", "क"], mr: ["Devanagari", "क"],
  ml: ["Malayalam", "ക"], bn: ["Bengali", "ক"], ar: ["Arabic", "ع"],
};

/** Fonts load when their letters are first shown, which may be when there is no connection. */
async function keepFonts(...languages: string[]): Promise<void> {
  if (!import.meta.env.PROD) return;
  for (const [script, letter] of languages.flatMap((l) => (SCRIPT[l] ? [SCRIPT[l]] : []))) {
    await document.fonts.load(`400 1rem "Noto Sans ${script} Variable"`, letter);
  }
  const loaded = performance.getEntriesByType("resource").map((e) => e.name);
  await Promise.all(loaded.filter((url) => url.endsWith(".woff2")).map((url) => fetch(url)));
}

export async function keep(me: Me, language: string): Promise<void> {
  const now = Date.now();
  const copy: Copy = {
    userId: me.id, name: me.display_name, org: { id: me.org.id, name: me.org.name }, uiLanguage: me.language, language,
    serverTime: null, deviceTime: now, seen: now, turnedBack: false,
    guides: [], lessons: [], restricted: 0, otherLanguage: 0, refused: 0,
  };
  await inTurn(async () => {
    await vault.create();
    await vault.write([{ store: "meta", id: "copy", value: copy }]);
    show({ copy, error: null });
  });
  await sync();
  try {
    // Asks the browser not to delete this when space runs out. It may still do so.
    await (navigator.storage as StorageManager | undefined)?.persist();
    await keepApp(true);
    await keepFonts(me.language, language);
  } catch (error) {
    show({ error });
  }
}

/** Another language replaces the guides at the next check, which follows at once. */
export async function keepIn(language: string): Promise<void> {
  await change((c) => ({ ...c, language }));
  await sync();
  await keepFonts(language).catch(() => undefined);
}

/** Everything on this phone, at once and without a connection. */
export async function forget(): Promise<void> {
  if (!supported()) return;
  await inTurn(async () => {
    await vault.wipe().catch(() => undefined);
    show({ copy: null, syncing: null, error: null });
  });
  await keepApp(false).catch(() => undefined);
}

export async function removeCopy(): Promise<void> {
  await forget();
  await unwrap(client.DELETE("/api/field/copy", HOME));
}

// ------------------------------------------------------------------ what happened offline

type Happened = Omit<Event, "seconds_ago"> & { at: number };

export async function note(event: Omit<Happened, "id" | "at">): Promise<void> {
  const id = crypto.randomUUID();
  await inTurn(() => vault.write([{ store: "queue", id, value: { ...event, id, at: Date.now() } satisfies Happened }]));
}

export async function lessonRead(lesson: Lesson): Promise<void> {
  await note({ kind: "lesson", course_id: lesson.course_id, step_id: lesson.step_id });
  await change((c) => ({ ...c, lessons: c.lessons.map((x) => (x.step_id === lesson.step_id ? { ...x, done: true } : x)) }));
}

// ------------------------------------------------------------------ a connection

const held = (copy: Copy) => copy.guides.flatMap((g) => (g.record ? [g.version_id] : []));

/** What may stay, with where its text lies if that is still the same text. */
function merge(copy: Copy, plan: Plan, now: number): Copy {
  const guides = new Map(copy.guides.map((g) => [`${g.key}/${g.stamp}`, g]));
  const lessons = new Map(copy.lessons.map((x) => [x.step_id, x]));
  return {
    ...copy,
    serverTime: plan.server_time, deviceTime: now, seen: now, turnedBack: false,
    guides: plan.guides.map((g) => {
      const { record, contact } = guides.get(`${g.key}/${g.stamp}`) ?? {};
      return { ...g, ...(record && { record, contact: contact ?? null }) };
    }),
    lessons: plan.lessons.map((x) => {
      const mine = lessons.get(x.step_id);
      // Done here and not reported yet still counts as done.
      return { ...x, done: x.done || (mine?.done ?? false), ...(mine?.record && { record: mine.record }) };
    }),
    restricted: plan.restricted,
    otherLanguage: plan.other_language,
  };
}

const batches = <T,>(items: T[], size = BATCH) => Array.from({ length: Math.ceil(items.length / size) }, (_, i) => items.slice(i * size, (i + 1) * size));

class Gone extends Error {}

async function renew(): Promise<void> {
  const start = await load();
  if (!start) return;
  const same = (c: Copy | null) => {
    if (c?.userId !== start.userId || c.language !== start.language) throw new Gone();
    return c;
  };
  const plan = await unwrap(client.POST("/api/field/sync", { ...HOME, body: { language: start.language, held: held(start) } }));

  // First remove. A withdrawn guide is off the phone before anything new is on it.
  const texts = await vault.ids("texts");
  let copy = same(
    await change(
      (c) => (c.userId === start.userId && c.language === start.language ? merge(c, plan, Date.now()) : c),
      (c) => {
        const used = new Set([...c.guides, ...c.lessons].map((x) => x.record));
        return texts.filter((id) => !used.has(id)).map((id) => ({ store: "texts", id }));
      },
    ),
  );

  const guides = copy.guides.filter((g) => !g.record);
  const lessons = copy.lessons.filter((x) => !x.record);
  const all = guides.length + lessons.length;
  let done = 0;
  const arrived = async (texts: Map<string, { stamp?: string; value: unknown; contact?: string | null }>, size: number) => {
    const records = new Map([...texts.keys()].map((id) => [id, crypto.randomUUID() as string]));
    copy = same(
      await change(
        (c) => ({
          ...c,
          guides: c.guides.map((g) => {
            const got = texts.get(g.key);
            const record = records.get(g.key);
            return got && record && got.stamp === g.stamp ? { ...g, record, contact: got.contact ?? null } : g;
          }),
          lessons: c.lessons.map((x) => {
            const record = records.get(x.step_id);
            return record ? { ...x, record } : x;
          }),
        }),
        () => [...texts].flatMap(([id, x]) => ({ store: "texts" as const, id: records.get(id) ?? "", value: x.value })),
      ),
    );
    done += size;
    show({ syncing: { done, all } });
  };
  show({ syncing: { done, all } });
  for (const some of batches(guides)) {
    const got = await unwrap(client.POST("/api/field/guides", { ...HOME, body: { language: copy.language, keys: some.map((g) => g.key) } }));
    await arrived(new Map(got.map((g) => [g.key, { stamp: g.stamp, value: g.answer, contact: g.answer.escalation_route ?? null }])), some.length);
  }
  for (const some of batches(lessons)) {
    const steps = some.map(({ course_id, step_id }) => ({ course_id, step_id }));
    const got = await unwrap(client.POST("/api/field/lessons", { ...HOME, body: { steps } }));
    await arrived(new Map(got.map((x) => [x.step_id, { value: x.parts }])), some.length);
  }
  await report(copy);
}

/** Sent in the order in which it happened. What the service refuses is not sent again. */
async function report(copy: Copy): Promise<void> {
  const ids = await vault.ids("queue");
  const queue = (await Promise.all(ids.map((id) => vault.read<Happened>("queue", id)))).filter((e) => e !== undefined);
  queue.sort((a, b) => a.at - b.at);
  let refused = 0;
  for (const some of queue.length ? batches(queue, 200) : [[]]) {
    const events = some.map(({ at, ...e }) => ({ ...e, seconds_ago: Math.max(0, Math.round((Date.now() - at) / 1000)) }));
    try {
      refused += (await unwrap(client.POST("/api/field/finish", { ...HOME, body: { held: held(copy), events } }))).refused.length;
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 422) throw error;
    }
    await inTurn(() => vault.write(some.map((e) => ({ store: "queue", id: e.id }))));
  }
  if (queue.length) await change((c) => ({ ...c, refused }));
}

let running: Promise<void> | null = null;

/** Compare with the service and renew. Two tabs take turns; a second call waits for the first. */
export function sync(): Promise<void> {
  running ??= (async () => {
    show({ error: null, syncing: view.copy && { done: 0, all: 0 } });
    try {
      const locks = navigator.locks as LockManager | undefined;
      await (locks ? locks.request("swift-field-sync", renew) : renew());
    } catch (error) {
      if (!(error instanceof Gone)) show({ error });
    } finally {
      show({ syncing: null });
      running = null;
    }
  })();
  return running;
}

/** After signing in: the copy belongs to this person, or it goes. */
export async function settle(me: Me): Promise<void> {
  const copy = await load();
  if (!copy) return;
  if (copy.userId !== me.id || copy.org.id !== me.org.id) await forget();
  else await sync();
}
