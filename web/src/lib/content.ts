import type { Hazard } from "@/design/HazardCard";
import { en, type Key } from "@/locales/en";
import type { Schemas } from "./api";
import { LANGUAGES, type Translate } from "./i18n";

export type Version = Schemas["VersionOut"];
export type Block = Schemas["BlockOut"];
export type BlockType = Schemas["BlockIn"]["type"];
export type Translation = Schemas["TranslationOut"];
export type Media = Schemas["MediaOut"];

/** Guides may be written in more languages than the interface has. */
export const CONTENT_LANGUAGES: Record<string, string> = {
  ...LANGUAGES,
  fr: "Français",
  es: "Español",
  de: "Deutsch",
};
export const languageName = (code: string) => CONTENT_LANGUAGES[code] ?? code;

export const BLOCK_TYPES = [
  "step",
  "condition",
  "exception",
  "warning",
  "prohibition",
  "escalation",
  "note",
] as const satisfies readonly BlockType[];
export const isBlockType = (value: string): value is BlockType => (BLOCK_TYPES as readonly string[]).includes(value);

export const HAZARD_OF: Partial<Record<string, Hazard>> = { warning: "warning", prohibition: "prohibited" };

/** The catalogue's words for a code from the service, or the code itself when there are none. */
export function named(t: Translate, group: string, code: string): string {
  const key = `${group}.${code}`;
  return key in en ? t(key as Key) : code.replaceAll("_", " ");
}
