import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { en } from "@/locales/en";
import { contrastWithWhite, dayIn, deviceName, readableShade } from "./format";
import { direction, LANGUAGES, translate, type Language } from "./i18n";

const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("translations", () => {
  it.each(Object.keys(LANGUAGES) as Language[])("%s keeps every placeholder", (language) => {
    for (const key of Object.keys(en) as (keyof typeof en)[]) {
      expect(placeholders(translate(language, key)), key).toEqual(placeholders(en[key]));
    }
  });

  const scripts: Partial<Record<Language, RegExp>> = {
    kn: /\p{Script=Kannada}/u,
    ta: /\p{Script=Tamil}/u,
    te: /\p{Script=Telugu}/u,
    hi: /\p{Script=Devanagari}/u,
    ml: /\p{Script=Malayalam}/u,
    mr: /\p{Script=Devanagari}/u,
    bn: /\p{Script=Bengali}/u,
    ar: /\p{Script=Arabic}/u,
  };
  it.each(Object.entries(scripts))("%s is written in its own script", (language, script) => {
    const source = readFileSync(`src/locales/${language}.ts`, "utf8");
    expect(source).toContain("not been checked by a native reviewer");
    const other = /[\p{Script=Kannada}\p{Script=Tamil}\p{Script=Telugu}\p{Script=Devanagari}\p{Script=Malayalam}\p{Script=Bengali}\p{Script=Arabic}]/gu;
    for (const [, text = ""] of source.matchAll(/^ {2}"[^"]+": "(.*)",$/gm)) {
      expect(text).toMatch(script);
      // The danda is shared between Indic scripts, so it does not count as another script.
      for (const letter of text.replaceAll("।", "").match(other) ?? []) expect(letter).toMatch(script);
    }
  });

  it("falls back to English and fills in values", () => {
    expect(translate("kn", "people.edit", { name: "Asha" })).toBe("Edit Asha");
    expect(translate("en", "home.welcome")).toBe("Welcome, {name}");
  });

  it("lays out Arabic from the right", () => {
    expect(direction("ar")).toBe("rtl");
    expect(direction("ta")).toBe("ltr");
  });
});

it("computes contrast like the service does", () => {
  expect(contrastWithWhite("#1F4E79")).toBeGreaterThan(8);
  expect(contrastWithWhite("#FFD700")).toBeLessThan(1.5);
  expect(contrastWithWhite("red")).toBe(0);
  expect(contrastWithWhite(readableShade("#FFD700"))).toBeGreaterThanOrEqual(4.5);
  expect(readableShade("#1F4E79")).toBe("#1F4E79");
  expect(readableShade("red")).toBe("");
});

it("names devices", () => {
  expect(deviceName("Mozilla/5.0 (Linux; Android 14) AppleWebKit Chrome/120 Mobile Safari/537.36")).toBe("Chrome on Android");
  expect(deviceName("")).toBe("Browser");
});

it("never touches localStorage or session storage", () => {
  const files = readdirSync("src", { recursive: true, encoding: "utf8" }).filter((f) => /\.tsx?$/.test(f) && !f.includes("test"));
  for (const file of files) expect(readFileSync(`src/${file}`, "utf8"), file).not.toMatch(/(local|session)Storage\b|document\.cookie/);
});

it("names the day on the organisation's calendar, not on the server's", () => {
  // Half past seven in the evening in London is already tomorrow in Bengaluru.
  expect(dayIn("2027-01-12T19:30:00Z", "Asia/Kolkata", "en")).toBe("13 Jan 2027");
  expect(dayIn("2027-01-12T19:30:00Z", "Europe/London", "en")).toBe("12 Jan 2027");
});
