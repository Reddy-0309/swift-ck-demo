import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Check, ErrorNotice, Loading, Notice, Panel, SelectField, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { levelName } from "@/features/learn/Awards";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useSkills } from "./data";

type Outcomes = Schemas["Outcomes"];

function Form({ courseId, now, skills }: { courseId: string; now: Outcomes; skills: Schemas["SkillOut"][] }) {
  const { t } = useI18n();
  const [certificate, setCertificate] = useState(now.certificate !== null);
  const save = useChange<unknown>();
  const held = new Map((now.skills ?? []).map((s) => [s.skill_id, s.level]));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body: Outcomes = {
      certificate: certificate ? { months: v["months"] ? Number(v["months"]) : null, renew_days: Number(v["renew_days"] ?? 30) } : null,
      skills: skills.flatMap((s) => {
        const level = Number(v[`skill ${s.id}`]);
        return level > 0 ? [{ skill_id: s.id, level }] : [];
      }),
    };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/courses/{course_id}/outcomes", { params: { path: { course_id: courseId } }, body })));
  };
  return (
    <form className="grid gap-4" onSubmit={submit}>
      <Check label={t("awards.gives")} checked={certificate} onChange={(e) => setCertificate(e.target.checked)} />
      {certificate && (
        <div className="grid items-start gap-4 sm:grid-cols-2">
          <TextField name="months" type="number" min={1} max={120} label={t("awards.months")} hint={t("awards.monthsHint")} defaultValue={now.certificate?.months ?? ""} />
          <TextField name="renew_days" type="number" min={0} max={365} required label={t("awards.renew")} defaultValue={now.certificate?.renew_days ?? 30} />
        </div>
      )}
      {skills.length === 0 && <p className="text-muted">{t("awards.noSkills")}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        {skills.map((s) => (
          <SelectField key={s.id} name={`skill ${s.id}`} label={t("awards.level", { name: s.name })} defaultValue={held.get(s.id) ?? 0}>
            <option value={0}>{t("awards.noLevel")}</option>
            {[1, 2, 3].map((n) => (
              <option key={n} value={n}>
                {t(levelName(n))}
              </option>
            ))}
          </SelectField>
        ))}
      </div>
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <div>
        <Button type="submit" busy={save.isPending}>
          {t("app.save")}
        </Button>
      </div>
    </form>
  );
}

export function OutcomesPanel({ courseId }: { courseId: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const skills = useSkills();
  const now = useQuery({
    queryKey: key("outcomes", courseId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/courses/{course_id}/outcomes", { params: { path: { course_id: courseId } }, signal })),
  });
  const error = now.error ?? skills.error;
  return (
    <Panel title={t("awards.earns")}>
      <p className="max-w-prose">{t("awards.earnsHelp")}</p>
      {error && <ErrorNotice error={error} onRetry={() => void Promise.all([now.refetch(), skills.refetch()])} />}
      {!error && (now.isPending || skills.isPending) && <Loading />}
      {now.data && skills.data && <Form courseId={courseId} now={now.data} skills={skills.data} />}
    </Panel>
  );
}
