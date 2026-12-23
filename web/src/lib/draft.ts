import type { Schemas } from "./api";
import type { BlockType, Version } from "./content";

export const TAGS = [
  "audience",
  "task_ids",
  "situation_codes",
  "equipment_models",
  "asset_ids",
  "zone_ids",
  "workflow_states",
  "screen_ids",
] as const;
export type Field = "title" | "escalation_route" | (typeof TAGS)[number];

export interface EditBlock {
  /** The service's key, or one that starts with "new-" until the block is saved. */
  key: string;
  type: BlockType;
  text: string;
  uncited_reason: string;
  /** Only when the person chose a new passage. Otherwise the saved one stays. */
  cite?: Schemas["CitationIn"];
}

export interface Draft {
  fields: Record<Field, string>;
  blocks: EditBlock[];
}

export function draftOf(v: Version): Draft {
  const tags = Object.fromEntries(TAGS.map((f) => [f, v[f].join(", ")])) as Record<(typeof TAGS)[number], string>;
  return {
    fields: { title: v.title, escalation_route: v.escalation_route ?? "", ...tags },
    blocks: v.blocks.map((b) => ({
      key: b.key,
      type: b.type as BlockType,
      text: b.text,
      uncited_reason: b.uncited_reason ?? "",
    })),
  };
}

const split = (value: string) => value.split(",").map((x) => x.trim()).filter(Boolean);

export function bodyOf(draft: Draft, row_version: number): Schemas["DraftIn"] {
  const f = draft.fields;
  return {
    row_version,
    title: f.title,
    escalation_route: f.escalation_route.trim() || null,
    audience: split(f.audience),
    task_ids: split(f.task_ids),
    situation_codes: split(f.situation_codes),
    equipment_models: split(f.equipment_models),
    asset_ids: split(f.asset_ids),
    zone_ids: split(f.zone_ids),
    workflow_states: split(f.workflow_states),
    screen_ids: split(f.screen_ids),
    blocks: draft.blocks.map((b) => ({
      key: b.key.startsWith("new-") ? null : b.key,
      type: b.type,
      text: b.text,
      uncited_reason: b.uncited_reason.trim() || null,
      ...(b.cite ? { cite: b.cite } : {}),
    })),
  };
}

export const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export interface Conflict {
  /** A field name, a block key, or "order". */
  id: string;
  mine: string | null;
  theirs: string | null;
}
export type Choices = Record<string, "mine" | "theirs">;

/**
 * Put two edits of the same draft together. What only one person changed is taken as it is. Where
 * both changed the same thing it is a conflict, and a person chooses. Nothing is dropped silently.
 */
export function merge(base: Draft, mine: Draft, theirs: Draft, choices: Choices = {}): { draft: Draft; conflicts: Conflict[] } {
  const conflicts: Conflict[] = [];

  function pick<T>(id: string, b: T, m: T, t: T, show: (value: T) => string | null): T {
    if (same(m, t) || same(b, t)) return m;
    if (same(b, m)) return t;
    conflicts.push({ id, mine: show(m), theirs: show(t) });
    return choices[id] === "theirs" ? t : m;
  }

  const fields = { ...mine.fields };
  for (const name of Object.keys(fields) as Field[]) {
    fields[name] = pick(name, base.fields[name], mine.fields[name], theirs.fields[name], (v) => v);
  }

  const find = (d: Draft, key: string) => d.blocks.find((b) => b.key === key) ?? null;
  const keys = new Set([...mine.blocks, ...theirs.blocks].map((b) => b.key));
  const kept = new Map<string, EditBlock>();
  for (const key of keys) {
    const block = pick(key, find(base, key), find(mine, key), find(theirs, key), (b) => b && b.text);
    if (block) kept.set(key, block);
  }

  // Order: compare only the blocks that all three have.
  const everywhere = (d: Draft) => d.blocks.map((b) => b.key).filter((k) => find(base, k) && find(mine, k) && find(theirs, k));
  const position = (d: Draft) => everywhere(d).map((k) => (find(base, k)?.text ?? "").slice(0, 40)).join(" / ");
  const [b, m, t] = [everywhere(base), everywhere(mine), everywhere(theirs)];
  let first = mine;
  if (!same(m, t)) {
    if (same(b, m)) first = theirs;
    else if (!same(b, t)) {
      conflicts.push({ id: "order", mine: position(mine), theirs: position(theirs) });
      if (choices["order"] === "theirs") first = theirs;
    }
  }
  const other = first === mine ? theirs : mine;
  const order = first.blocks.map((x) => x.key);
  other.blocks.forEach((x, i) => {
    if (order.includes(x.key)) return;
    const before = other.blocks[i - 1]?.key;
    order.splice(before === undefined ? 0 : order.indexOf(before) + 1, 0, x.key);
  });
  return { draft: { fields, blocks: order.flatMap((k) => kept.get(k) ?? []) }, conflicts };
}
