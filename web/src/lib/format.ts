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

/** The day on which a moment fell where the organisation is. */
export function dayIn(moment: string, zone: string, language: Language): string {
  return day(wallTime(moment, zone), language);
}

/** "12 Jan 2027, 10:00 – 12:00 am", in the time of the organisation, wherever the reader is. */
export function period(start: string, end: string, zone: string, language: Language): string {
  const format = new Intl.DateTimeFormat(locale(language), { dateStyle: "medium", timeStyle: "short", timeZone: zone });
  return format.formatRange(new Date(start), new Date(end));
}

/** A moment as a date and time field shows it in this time zone: "2027-01-12T10:00". */
export function wallTime(moment: string | number, zone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  }).formatToParts(new Date(moment));
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}T${part("hour")}:${part("minute")}`;
}

/** The other way: what somebody typed as a time in this zone, as a moment. */
export function momentOf(typed: string, zone: string): string {
  const wanted = Date.parse(`${typed}Z`);
  let moment = wanted;
  // Twice, because the first step can cross a change of the clocks.
  for (let i = 0; i < 2; i++) moment += wanted - Date.parse(`${wallTime(moment, zone)}Z`);
  return new Date(moment).toISOString();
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

/** "Jan 2027", from the first day of that month. */
export function month(value: string, language: Language): string {
  return new Intl.DateTimeFormat(locale(language), { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value.slice(0, 10)}T00:00:00Z`));
}

/** "3 hours ago". Hours and minutes matter on a phone that cannot connect. */
export function ago(milliseconds: number, language: Language): string {
  const minutes = Math.round(milliseconds / 60_000);
  const format = new Intl.RelativeTimeFormat(locale(language));
  if (minutes < 60) return format.format(-minutes, "minute");
  return minutes < 48 * 60 ? format.format(-Math.round(minutes / 60), "hour") : format.format(-Math.round(minutes / 1440), "day");
}

/** Money travels as whole paise, so that no sum is ever rounded by a browser. */
export function money(paise: number): string {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(paise / 100);
}

/** Rupees as typed, in paise. */
export function paise(typed: string): number {
  return Math.round(Number(typed) * 100);
}
