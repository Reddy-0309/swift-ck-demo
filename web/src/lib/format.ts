import type { Language } from "./i18n";

/** Western digits in every language: people compare these with printed codes and forms. */
const locale = (language: Language) => `${language === "en" ? "en-IN" : language}-u-nu-latn`;

export function dateTime(value: string, language: Language): string {
  return new Intl.DateTimeFormat(locale(language), { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

/** A day without a time, such as "2027-01-10". It is the same day everywhere. */
export function day(value: string, language: Language): string {
  return new Intl.DateTimeFormat(locale(language), { dateStyle: "medium", timeZone: "UTC" }).format(new Date(`${value.slice(0, 10)}T00:00:00Z`));
}

/** "3:07", for a place in a video. */
export function clock(seconds: number): string {
  const s = Math.floor(seconds);
  const tail = `${String(Math.floor(s / 60) % 60).padStart(s >= 3600 ? 2 : 1, "0")}:${String(s % 60).padStart(2, "0")}`;
  return s >= 3600 ? `${Math.floor(s / 3600)}:${tail}` : tail;
}

export function roleName(role: string): string {
  const words = role.replaceAll("_", " ");
  return (words.charAt(0).toUpperCase() + words.slice(1)).replace("Sme", "Subject expert (SME)").replace("Qa", "QA");
}

/** "Chrome on Android". Good enough to recognise a device; never used for a decision. */
export function deviceName(agent: string): string {
  const find = (pairs: [RegExp, string][]) => pairs.find(([pattern]) => pattern.test(agent))?.[1];
  const browser = find([
    [/Edg\//, "Edge"],
    [/OPR\//, "Opera"],
    [/SamsungBrowser/, "Samsung Internet"],
    [/Firefox/, "Firefox"],
    [/Chrome/, "Chrome"],
    [/Safari/, "Safari"],
  ]);
  const system = find([
    [/Android/, "Android"],
    [/iPhone|iPad/, "iOS"],
    [/Windows/, "Windows"],
    [/Mac OS/, "macOS"],
    [/Linux/, "Linux"],
  ]);
  return [browser ?? "Browser", system].filter(Boolean).join(" on ");
}

export function contrastWithWhite(colour: string): number {
  if (!/^#[0-9a-f]{6}$/i.test(colour)) return 0;
  const channel = (at: number) => {
    const c = parseInt(colour.slice(at, at + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 1.05 / (0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5) + 0.05);
}

/** The nearest darker shade that white text is readable on. The service uses the same steps. */
export function readableShade(colour: string): string {
  if (!/^#[0-9a-f]{6}$/i.test(colour)) return "";
  let rgb = [1, 3, 5].map((at) => parseInt(colour.slice(at, at + 2), 16));
  let shade = colour;
  while (contrastWithWhite(shade) < 4.5) {
    rgb = rgb.map((c) => Math.floor(c * 0.94));
    shade = `#${rgb.map((c) => c.toString(16).padStart(2, "0")).join("").toUpperCase()}`;
  }
  return shade;
}
