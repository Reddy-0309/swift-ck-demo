import { type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, SelectField, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { momentOf, wallTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useChoices } from "./data";

export function PlanDialog({ session, onClose }: { session: Schemas["SessionDetail"] | null; onClose: () => void }) {
  const { t } = useI18n();
  const { org } = useMe();
  const choices = useChoices(true);
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const plan = {
      title: v["title"] ?? "",
      place: v["place"] ?? "",
      meeting_url: v["meeting_url"]?.trim() || null,
      instructor_id: v["instructor_id"] || null,
      starts_at: momentOf(v["starts_at"] ?? "", org.timezone),
      ends_at: momentOf(v["ends_at"] ?? "", org.timezone),
      capacity: Number(v["capacity"]),
    };
    const [course_id = "", step_key = ""] = (v["step"] ?? "").split(" ");
    if (save.isPending) return;
    save.mutate(() =>
      unwrap(
        session
          ? client.PUT("/api/sessions/{session_id}", { params: { path: { session_id: session.id } }, body: { ...plan, row_version: session.row_version } })
          : client.POST("/api/sessions", { body: { ...plan, course_id, step_key } }),
      ),
    );
  };
  const steps = choices.data?.steps ?? [];
  return (
    <Dialog title={t(session ? "training.change" : "training.plan")} onClose={onClose}>
      <ErrorNotice error={choices.error} />
      {choices.isPending && <Loading />}
      {choices.data && !session && steps.length === 0 && <Notice>{t("training.noSteps")}</Notice>}
      {choices.data && (session ?? steps.length > 0) && (
        <form className="grid gap-4" onSubmit={submit}>
          {!session && (
            <SelectField name="step" required label={t("training.step")} defaultValue="">
              <option value="">{t("courses.choose")}</option>
              {steps.map((s) => (
                <option key={s.step_key} value={`${s.course_id} ${s.step_key}`}>
                  {s.course}: {s.step}
                </option>
              ))}
            </SelectField>
          )}
          <TextField name="title" required maxLength={200} label={t("courses.name")} defaultValue={session?.title} />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField name="starts_at" type="datetime-local" required label={t("training.starts")} defaultValue={session ? wallTime(session.starts_at, org.timezone) : ""} />
            <TextField name="ends_at" type="datetime-local" required label={t("training.ends")} defaultValue={session ? wallTime(session.ends_at, org.timezone) : ""} />
          </div>
          <p className="text-sm text-muted">{t("training.zone", { zone: org.timezone })}</p>
          <TextField name="place" maxLength={300} label={t("training.place")} hint={t("training.placeHint")} defaultValue={session?.place} />
          <TextField name="meeting_url" type="url" pattern="https://.*" maxLength={1000} dir="ltr" label={t("training.link")} hint={t("training.linkHint")} defaultValue={session?.meeting_url ?? ""} />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField name="instructor_id" label={t("training.instructor")} defaultValue={session?.instructor_id ?? ""}>
              <option value="">{t("training.nobody")}</option>
              {choices.data.instructors.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </SelectField>
            <TextField name="capacity" type="number" required min={1} max={1000} label={t("training.capacity")} defaultValue={session?.capacity ?? 20} />
          </div>
          <ErrorNotice error={save.error} />
          <div>
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t(session ? "app.save" : "training.plan")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
