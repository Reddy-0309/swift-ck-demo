import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, TextField } from "@/design/ui";
import { moved, RowTools } from "@/features/courses/parts";
import { useChange, useKeys } from "@/features/knowledge/data";
import { In, LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useChecklists } from "./data";

type Question = Schemas["SurveyQuestion"];

function SurveyForm({ courseId, survey }: { courseId: string; survey: Schemas["SurveyOut"] | null }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(survey?.open ?? true);
  const [questions, setQuestions] = useState<Question[]>(survey?.questions ?? [{ kind: "rating", text: t("survey.first") }]);
  const save = useChange<unknown>();
  const put = (i: number, part: Partial<Question>) => setQuestions(questions.map((q, at) => (at === i ? { ...q, ...part } : q)));
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(() =>
          unwrap(client.PUT("/api/courses/{course_id}/survey", { params: { path: { course_id: courseId } }, body: { open, questions, row_version: survey?.row_version ?? null } })),
        );
      }}
    >
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <ol className="grid gap-4">
        {questions.map((q, i) => (
          <li key={i} className="grid gap-3 border-t border-line pt-3 sm:grid-cols-[1fr_12rem_auto] sm:items-end">
            <TextField label={t("survey.questionN", { n: i + 1 })} value={q.text} required maxLength={300} onChange={(e) => put(i, { text: e.target.value })} />
            <SelectField label={t("survey.kind")} value={q.kind} onChange={(e) => put(i, { kind: e.target.value === "text" ? "text" : "rating" })}>
              <option value="rating">{t("survey.rating")}</option>
              <option value="text">{t("survey.text")}</option>
            </SelectField>
            <RowTools
              name={t("survey.questionN", { n: i + 1 })}
              first={i === 0}
              last={i === questions.length - 1}
              onMove={(by) => setQuestions(moved(questions, i, by))}
              onRemove={() => setQuestions(questions.filter((_, at) => at !== i))}
            />
          </li>
        ))}
      </ol>
      <Check label={t("survey.open")} checked={open} onChange={(e) => setOpen(e.target.checked)} />
      <div className="flex flex-wrap gap-3">
        <Button disabled={questions.length >= 20} onClick={() => setQuestions([...questions, { kind: "rating", text: "" }])}>
          {t("survey.add")}
        </Button>
        <Button type="submit" kind="primary" disabled={questions.length === 0} busy={save.isPending}>
          {t("survey.save")}
        </Button>
      </div>
    </form>
  );
}

function ChecklistForm({ courseId, language, list, onClose }: { courseId: string; language: string; list: Schemas["ChecklistOut"] | null; onClose: () => void }) {
  const { t } = useI18n();
  const [items, setItems] = useState<Schemas["ChecklistItem"][]>(list?.items ?? [{ text: "" }]);
  const save = useChange<unknown>(onClose);
  return (
    <Dialog wide title={list ? list.title : t("checklist.new")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const form = formValues(e.currentTarget);
          const body = { title: form.title ?? "", language: form.language ?? "", course_id: courseId, items };
          save.mutate(() =>
            list
              ? unwrap(client.PUT("/api/checklists/{checklist_id}", { params: { path: { checklist_id: list.id } }, body: { ...body, row_version: list.row_version } }))
              : unwrap(client.POST("/api/checklists", { body })),
          );
        }}
      >
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("courses.name")} defaultValue={list?.title} required maxLength={200} />
        <LanguageSelect name="language" label={t("people.language")} defaultValue={list?.language ?? language} />
        {items.map((x, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[1fr_auto] sm:items-end">
            <TextField label={t("checklist.itemN", { n: i + 1 })} value={x.text} required maxLength={300} onChange={(e) => setItems(items.map((y, at) => (at === i ? { ...y, text: e.target.value } : y)))} />
            <RowTools name={t("checklist.itemN", { n: i + 1 })} first={i === 0} last={i === items.length - 1} onMove={(by) => setItems(moved(items, i, by))} onRemove={() => setItems(items.filter((_, at) => at !== i))} />
          </div>
        ))}
        <div className="flex flex-wrap gap-3">
          <Button disabled={items.length >= 30} onClick={() => setItems([...items, { text: "" }])}>
            {t("checklist.add")}
          </Button>
          <Button type="submit" kind="primary" disabled={items.length === 0} busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** How the results of one course are measured: what people are asked, and what managers look for. */
export function Measuring({ courseId, language }: { courseId: string; language: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const survey = useQuery({
    queryKey: key("survey", courseId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/courses/{course_id}/survey", { params: { path: { course_id: courseId } }, signal })),
  });
  const lists = useChecklists();
  const own = lists.data?.filter((c) => c.course_id === courseId) ?? [];
  const [open, setOpen] = useState<Schemas["ChecklistOut"] | "new" | null>(null);
  const change = useChange<unknown>();
  return (
    <>
      <Panel title={t("survey.title")}>
        <p className="max-w-prose">{t("survey.help")}</p>
        {survey.error && <ErrorNotice error={survey.error} onRetry={() => void survey.refetch()} />}
        {survey.isPending && <Loading />}
        {survey.data !== undefined && <SurveyForm key={survey.data?.row_version ?? 0} courseId={courseId} survey={survey.data} />}
      </Panel>
      <Panel title={t("checklist.title")}>
        <p className="max-w-prose">{t("checklist.help")}</p>
        {open && <ChecklistForm courseId={courseId} language={language} list={open === "new" ? null : open} onClose={() => setOpen(null)} />}
        {lists.error && <ErrorNotice error={lists.error} onRetry={() => void lists.refetch()} />}
        <ErrorNotice error={change.error} />
        <ul className="divide-y divide-line">
          {own.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
              <span>
                <In language={c.language}>{c.title}</In> <span className="text-muted">{t("checklist.items", { n: c.items.length })}</span>
              </span>
              <span className="flex gap-3">
                <Button aria-label={t("kpi.editName", { name: c.title })} onClick={() => setOpen(c)}>
                  {t("impact.edit")}
                </Button>
                <Button
                  aria-label={t("checklist.archiveOf", { name: c.title })}
                  busy={change.isPending}
                  onClick={() => {
                    if (confirm(t("checklist.sure"))) change.mutate(() => unwrap(client.DELETE("/api/checklists/{checklist_id}", { params: { path: { checklist_id: c.id } } })));
                  }}
                >
                  {t("checklist.archive")}
                </Button>
              </span>
            </li>
          ))}
        </ul>
        <div>
          <Button onClick={() => setOpen("new")}>{t("checklist.new")}</Button>
        </div>
      </Panel>
    </>
  );
}
