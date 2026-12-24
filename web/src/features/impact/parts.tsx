import { useSearchParams } from "react-router";
import { SelectField } from "@/design/ui";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { quarterName } from "./data";

export function QuarterSelect({ quarters, now }: { quarters: string[]; now: string }) {
  const { t } = useI18n();
  const [, setParams] = useSearchParams();
  return (
    <div className="max-w-xs">
      <SelectField
        label={t("impact.quarter")}
        value={now}
        onChange={(e) => {
          const quarter = e.target.value;
          setParams((p) => {
            p.set("quarter", quarter);
            return p;
          });
        }}
      >
        {quarters.map((q) => (
          <option key={q} value={q}>
            {quarterName(q, t)}
          </option>
        ))}
      </SelectField>
    </div>
  );
}

/** What the figures above mean, in the same words as in the report. Always open: it belongs to them. */
export function Meaning({ of, parts }: { of: Record<string, string>; parts: string[] }) {
  const { t } = useI18n();
  return (
    <dl className="grid max-w-prose gap-2 border-t border-line pt-3 text-sm">
      {parts.map((p) => (
        <div key={p}>
          <dt className="inline font-semibold">{t(`meaning.${p}` as Key)}: </dt>
          <dd className="inline text-muted">{of[p]}</dd>
        </div>
      ))}
    </dl>
  );
}
