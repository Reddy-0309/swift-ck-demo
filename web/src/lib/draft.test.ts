import { describe, expect, it } from "vitest";
import { merge, type Draft, type EditBlock } from "./draft";

const block = (key: string, text = key): EditBlock => ({ key, type: "step", text, uncited_reason: "" });
const draft = (blocks: EditBlock[], title = "Pump"): Draft => ({
  fields: {
    title, escalation_route: "", audience: "", task_ids: "", situation_codes: "", equipment_models: "",
    asset_ids: "", zone_ids: "", workflow_states: "", screen_ids: "",
  },
  blocks,
});
const base = draft([block("a"), block("b"), block("c")]);
const texts = (d: Draft) => d.blocks.map((b) => b.text);

describe("merging two edits of one draft", () => {
  it("keeps both when they touch different things", () => {
    const mine = draft([block("a", "A by me"), block("b"), block("c"), block("new-1", "added by me")]);
    const theirs = draft([block("a"), block("x", "added by them"), block("b"), block("c", "C by them")], "Pump 2");
    const { draft: out, conflicts } = merge(base, mine, theirs);
    expect(conflicts).toEqual([]);
    expect(texts(out)).toEqual(["A by me", "added by them", "b", "C by them", "added by me"]);
    expect(out.fields.title).toBe("Pump 2");
  });

  it("asks when both changed the same block, and does as told", () => {
    const mine = draft([block("a", "mine"), block("b"), block("c")]);
    const theirs = draft([block("a", "theirs"), block("b"), block("c")]);
    expect(merge(base, mine, theirs).conflicts).toEqual([{ id: "a", mine: "mine", theirs: "theirs" }]);
    expect(texts(merge(base, mine, theirs, { a: "mine" }).draft)[0]).toBe("mine");
    expect(texts(merge(base, mine, theirs, { a: "theirs" }).draft)[0]).toBe("theirs");
  });

  it("asks when one person removed what the other changed", () => {
    const mine = draft([block("a"), block("c")]);
    const theirs = draft([block("a"), block("b", "changed"), block("c")]);
    expect(merge(base, mine, theirs).conflicts).toEqual([{ id: "b", mine: null, theirs: "changed" }]);
    expect(texts(merge(base, mine, theirs, { b: "theirs" }).draft)).toEqual(["a", "changed", "c"]);
    expect(texts(merge(base, mine, theirs, { b: "mine" }).draft)).toEqual(["a", "c"]);
  });

  it("follows a new order from either side and asks when the two differ", () => {
    const mine = draft([block("c"), block("a"), block("b")]);
    const text = draft([block("a"), block("b", "B by them"), block("c")]);
    expect(texts(merge(base, mine, text).draft)).toEqual(["c", "a", "B by them"]);
    expect(texts(merge(base, text, mine).draft)).toEqual(["c", "a", "B by them"]);
    const theirs = draft([block("b"), block("a"), block("c")]);
    expect(merge(base, mine, theirs).conflicts.map((c) => c.id)).toEqual(["order"]);
    expect(texts(merge(base, mine, theirs, { order: "theirs" }).draft)).toEqual(["b", "a", "c"]);
  });

  it("agrees when both made the same change", () => {
    const both = draft([block("a", "same"), block("c")]);
    expect(merge(base, both, structuredClone(both))).toEqual({ draft: both, conflicts: [] });
  });
});
