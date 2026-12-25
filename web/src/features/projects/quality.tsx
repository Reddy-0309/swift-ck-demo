import { useState, type SyntheticEvent } from "react";
import { Button, Dialog, ErrorNotice, Notice, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";

export type Defect = Schemas["DefectListed"];
export type Severity = Defect["severity"];
export const SEVERITIES = ["critical", "major", "minor", "trivial"] as const;
export const OUTCOMES = ["passed", "failed", "blocked"] as const;

export function SeverityTag({ of }: { of: Severity }) {
  const { t } = useI18n();
  return <Tag kind={of === "critical" || of === "major" ? "bad" : "plain"}>{t(`severity.${of}`)}</Tag>;
}

export function StateTag({ of }: { of: Defect }) {
  const { t } = useI18n();
  if (of.closed_as === "not_a_defect") return <Tag>{t("defectState.not_a_defect")}</Tag>;
  return <Tag kind={of.state === "closed" ? "good" : of.state === "open" ? "strong" : "plain"}>{t(`defectState.${of.state}`)}</Tag>;
}

export function OutcomeTag({ of }: { of: (typeof OUTCOMES)[number] }) {
  const { t } = useI18n();
  return <Tag kind={of === "passed" ? "good" : "bad"}>{t(`outcome.${of}`)}</Tag>;
}

export function SeverityField({ value }: { value?: Severity }) {
  const { t } = useI18n();
  return (
    <SelectField name="severity" label={t("defect.severity")} defaultValue={value ?? ""} required>
      {!value && <option value="">{t("intake.choose")}</option>}
      {SEVERITIES.map((s) => (
        <option key={s} value={s}>
          {t(`severityHelp.${s}`)}
        </option>
      ))}
    </SelectField>
  );
}

export function DefectFields() {
  const { t } = useI18n();
  const [many, setMany] = useState(false);
  return (
    <>
      <TextField name="title" label={t("defect.title")} required maxLength={200} />
      <TextArea name="body" label={t("defect.body")} hint={t("defect.bodyHint")} rows={4} required maxLength={4000} />
      <SeverityField />
      <TextField
        name="pictures"
        type="file"
        multiple
        accept=".png,.jpg,.jpeg,.webp"
        label={t("defect.pictures")}
        hint={t("defect.picturesHint")}
        error={many ? t("defect.tooMany") : undefined}
        onChange={(e) => {
          const over = (e.target.files?.length ?? 0) > 5;
          e.target.setCustomValidity(over ? t("defect.tooMany") : "");
          setMany(over);
        }}
      />
    </>
  );
}

/** What the fields above hold. Sends the pictures first. */
export async function readDefect(form: HTMLFormElement): Promise<Schemas["DefectNew"]> {
  const v = formValues(form);
  const files = new FormData(form).getAll("pictures").filter((f) => f instanceof File && f.size > 0) as File[];
  const picture_ids: string[] = [];
  for (const f of files) picture_ids.push(await upload("defect", f));
  return { title: v["title"] ?? "", body: v["body"] ?? "", severity: SEVERITIES.find((s) => s === v["severity"]) ?? "major", picture_ids };
}

export function ReportDefect({ buildId, onClose }: { buildId: string; onClose: () => void }) {
  const { t } = useI18n();
  const send = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    if (send.isPending) return;
    send.mutate(async () => unwrap(client.POST("/api/builds/{build_id}/defects", { params: { path: { build_id: buildId } }, body: await readDefect(form) })));
  };
  return (
    <Dialog title={t("quality.report")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={send.error} />
        <DefectFields />
        {send.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={send.isPending}>
            {t("quality.report")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
