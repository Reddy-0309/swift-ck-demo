import { Button, TextField } from "@/design/ui";
import { contrastWithWhite, readableShade } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export const readable = (colour: string) => contrastWithWhite(colour) >= 4.5;

/** A colour with the check that the service repeats: white text has to be readable on it. */
export function ColourField({ label, hint, sample, value, onChange, optional }: {
  label: string;
  hint: string;
  sample: string;
  value: string;
  onChange: (colour: string) => void;
  optional?: boolean;
}) {
  const { t } = useI18n();
  const ratio = contrastWithWhite(value);
  const shade = value && ratio < 4.5 ? readableShade(value) : "";
  return (
    <div className="grid gap-2">
      <TextField
        label={label}
        hint={hint}
        value={value}
        pattern="#[0-9a-fA-F]{6}"
        maxLength={7}
        dir="ltr"
        onChange={(e) => onChange(e.target.value)}
        error={value && ratio < 4.5 ? t("settings.contrast", { ratio: ratio.toFixed(1) }) : undefined}
        required={!optional}
      />
      {shade && (
        <div>
          <Button onClick={() => onChange(shade)}>{t("settings.useShade", { colour: shade })}</Button>
        </div>
      )}
      {value && ratio >= 4.5 && (
        <div className="flex flex-wrap items-center gap-3">
          <span aria-hidden className="rounded-md px-4 py-2 font-semibold text-white" style={{ background: value }}>
            {sample}
          </span>
          <span className="text-sm text-muted">{t("settings.contrast", { ratio: ratio.toFixed(1) })}</span>
        </div>
      )}
    </div>
  );
}
