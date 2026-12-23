import type { ReactNode } from "react";
import { HazardCard } from "@/design/HazardCard";
import { SelectField, Tag } from "@/design/ui";
import { CONTENT_LANGUAGES, HAZARD_OF, languageName, named } from "@/lib/content";
import { direction, isLanguage, translate, useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";

/** Everything between the first and last Latin letter or digit of a run, such as "V-12" or "60 °C". */
const LATIN = /([-−+]?[A-Za-z0-9](?:[\w°%.,:/+ -]*[A-Za-z0-9°%])?)/;

/** Keeps codes and numbers readable inside right-to-left text. */
export function Isolated({ text, language }: { text: string; language: string }) {
  if (direction(language) === "ltr") return <>{text}</>;
  return (
    <>
      {text.split(LATIN).map((piece, i) =>
        i % 2 ? (
          <bdi key={i} dir="ltr">
            {piece}
          </bdi>
        ) : (
          piece
        ),
      )}
    </>
  );
}

export function In({ language, children }: { language: string; children: ReactNode }) {
  return (
    <span lang={language} dir={direction(language)}>
      {children}
    </span>
  );
}

export function LanguageName({ code }: { code: string }) {
  return <span lang={code}>{languageName(code)}</span>;
}

export function LanguageSelect({
  label,
  without = [],
  ...rest
}: { label: string; without?: string[] } & React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <SelectField label={label} {...rest}>
      {Object.entries(CONTENT_LANGUAGES)
        .filter(([code]) => !without.includes(code))
        .map(([code, name]) => (
          <option key={code} value={code} lang={code}>
            {name}
          </option>
        ))}
    </SelectField>
  );
}

const GOOD = ["published", "approved", "ready", "current"];
const BAD = ["withdrawn", "suspended", "failed", "stale", "withdrawn_content"];

export function StateTag({ state, group = "state" }: { state: string; group?: string }) {
  const { t } = useI18n();
  const kind = GOOD.includes(state) ? "good" : BAD.includes(state) ? "bad" : "strong";
  return <Tag kind={kind}>{named(t, group, state)}</Tag>;
}

export function RiskTag({ risk }: { risk: string }) {
  const { t } = useI18n();
  return <Tag kind={risk === "HIGH" ? "bad" : "plain"}>{named(t, "risk", risk)}</Tag>;
}

export interface Line {
  id: string;
  type: string;
  text: string;
}

/** Guide text the way a reader sees it: numbered steps, and every hazard as its own card. */
export function GuideText({ lines, language }: { lines: Line[]; language: string }) {
  // The name of a block follows the language of the text, like the heading of a hazard card.
  const heading = isLanguage(language) ? language : "en";
  const steps = new Map(lines.filter((l) => l.type === "step").map((l, i) => [l.id, i + 1]));
  return (
    <div lang={language} dir={direction(language)} className="grid gap-3">
      {lines.map((line) => {
        const words = <Isolated text={line.text} language={language} />;
        const hazard = HAZARD_OF[line.type];
        if (hazard) {
          return (
            <HazardCard key={line.id} kind={hazard} language={heading} textLanguage={language}>
              <p>{words}</p>
            </HazardCard>
          );
        }
        const step = steps.get(line.id);
        return (
          <div key={line.id} className="flex gap-3">
            {step === undefined ? (
              <span className="sr-only" lang={heading}>
                {translate(heading, `block.${line.type}` as Key)}
              </span>
            ) : (
              <span className="min-w-7 text-end text-lg font-bold tabular-nums">
                <bdi>{step}</bdi>.
              </span>
            )}
            <p className={step === undefined ? "border-s-4 border-control ps-3" : ""}>{words}</p>
          </div>
        );
      })}
    </div>
  );
}
