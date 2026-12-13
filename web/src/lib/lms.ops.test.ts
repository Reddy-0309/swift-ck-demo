import { describe, expect, it } from "vitest";
import { brandVars, certLabel, contrastRatio, mix, toCsv } from "./lms";
import { chunkPlan } from "./upload";

describe("chunkPlan", () => {
  it("splits a file into pieces that cover it exactly once", () => {
    const plan = chunkPlan(10, 4);
    expect(plan).toEqual([
      { index: 0, start: 0, end: 4 },
      { index: 1, start: 4, end: 8 },
      { index: 2, start: 8, end: 10 },
    ]);
  });
  it("handles an exact multiple and an empty file", () => {
    expect(chunkPlan(8, 4)).toHaveLength(2);
    expect(chunkPlan(0, 4)).toEqual([]);
  });
});

describe("colour helpers", () => {
  it("measures contrast against white", () => {
    expect(contrastRatio("#000000")).toBeCloseTo(21, 0);
    expect(contrastRatio("#ffffff")).toBeCloseTo(1, 1);
    expect(contrastRatio("#ffee00")).toBeLessThan(4.5);
    expect(contrastRatio("#124a8c")).toBeGreaterThan(7);
  });
  it("mixes towards black and white", () => {
    expect(mix("#808080", -0.5)).toBe("#404040");
    expect(mix("#000000", 1)).toBe("#ffffff");
  });
  it("only re-colours with a readable colour", () => {
    expect(brandVars("#124a8c")["--blue"]).toBe("#124a8c");
    expect(brandVars("#ffee00")).toEqual({});
    expect(brandVars("not a colour")).toEqual({});
    expect(brandVars(null)).toEqual({});
  });
});

describe("certLabel", () => {
  it("is quiet when a certificate never expires", () => {
    expect(certLabel("no_expiry", null)).toBeNull();
    expect(certLabel(null, null)).toBeNull();
  });
  it("says what to do", () => {
    expect(certLabel("valid", "2027-06-01T00:00:00Z")).toMatch(/^Valid until/);
    expect(certLabel("expiring", "2027-06-01T00:00:00Z")).toMatch(/^Renew by/);
    expect(certLabel("expired", "2026-01-01T00:00:00Z")).toMatch(/^Expired/);
  });
});

describe("toCsv", () => {
  it("quotes commas, quotes and line breaks", () => {
    expect(toCsv([["a", "b,c"], ['say "hi"', "x\ny"]])).toBe('a,"b,c"\r\n"say ""hi""","x\ny"');
  });
});
