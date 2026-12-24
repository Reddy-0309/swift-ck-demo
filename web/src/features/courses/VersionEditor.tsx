import { useState, type SyntheticEvent } from "react";
import { Button, Check, ErrorNotice, Notice, Panel, SelectField, TextArea, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { same } from "@/lib/draft";
import { clock } from "@/lib/format";
import { direction, useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { useUnsaved } from "@/lib/useUnsaved";
import { useBanks, useCourseGuides, useCourseware, useVideos } from "./data";
import { moved, Picker, RowTools } from "./parts";
import { newQuestion, QuestionEditor } from "./QuestionEditor";

export type Version = Schemas["CourseVersionOut"];
type Step = Schemas["StepIn"];
type Body = Step["body"];
type BodyOf<K extends Body["kind"]> = Extract<Body, { kind: K }>;
type Block = Schemas["LessonBlock"];
interface Row {
  /** Only for this page. The service gives a new step its key when it is saved. */
  id: string;
  step: Step;
}

const EMPTY = {
  lesson: { kind: "lesson", blocks: [] },
  quiz: { kind: "quiz", draw: 0, shuffle: true, attempts: 0, pass_percent: 70, answers: "when_done", measures: "" },
  video: { kind: "video", watch_percent: 90, questions: [] },
  package: { kind: "package" },
  link: { kind: "link", url: "https://", note: "" },
  assignment: { kind: "assignment", instructions: "", rubric: [], pass_percent: 60 },
  session: { kind: "session", note: "" },
} satisfies Record<Body["kind"], Body>;
export const KINDS = Object.keys(EMPTY) as Body["kind"][];
const BLOCKS = ["heading", "text", "list", "note", "warning", "image"] as const;
const ANSWERS = ["never", "when_done", "always"] as const;

const draftOf = (v: Version) => ({
  title: v.title,
  description: v.description,
  language: v.language,
  ordered: v.ordered,
  rows: v.steps.map((s): Row => ({ id: s.key, step: { ...s, body: s.body } })),
});

function LessonFields({ body, language, onChange }: { body: BodyOf<"lesson">; language: string; onChange: (body: Body) => void }) {
  const { t } = useI18n();
  const picture = useChange<string>();
  const blocks = body.blocks ?? [];
  const set = (next: Block[]) => onChange({ ...body, blocks: next });
  const words = { lang: language, dir: direction(language) };
  return (
    <div className="grid gap-4">
      {blocks.map((b, i) => {
        const edit = (part: Partial<Block>) => set(blocks.map((x, j) => (i === j ? { ...x, ...part } : x)));
        const name = `${t(`lesson.${b.type}`)} ${i + 1}`;
        return (
          <div key={i} className="grid gap-3 border-s-4 border-line ps-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <SelectField label={t("lesson.type", { n: i + 1 })} value={b.type} onChange={(e) => edit({ type: BLOCKS.find((x) => x === e.target.value) ?? "text" })}>
                {BLOCKS.map((x) => (
                  <option key={x} value={x}>
                    {t(`lesson.${x}`)}
                  </option>
                ))}
              </SelectField>
              <RowTools name={name} first={i === 0} last={i === blocks.length - 1} onMove={(by) => set(moved(blocks, i, by))} onRemove={() => set(blocks.filter((_, j) => j !== i))} />
            </div>
            {b.type === "image" && (
              <>
                <TextField
                  type="file"
                  accept=".png,.jpg,.jpeg,.webp"
                  label={t(b.upload_id ? "lesson.replaceImage" : "lesson.chooseImage")}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) picture.mutate(() => upload("image", file), { onSuccess: (upload_id) => edit({ upload_id }) });
                  }}
                />
                {picture.isPending && <Notice>{t("studio.uploading")}</Notice>}
                <ErrorNotice error={picture.error} />
              </>
            )}
            <TextArea
              required={b.type !== "list"}
              maxLength={5000}
              label={t(b.type === "image" ? "lesson.describe" : b.type === "list" ? "lesson.before" : "lesson.words")}
              value={b.text ?? ""}
              onChange={(e) => edit({ text: e.target.value })}
              {...words}
            />
            {b.type === "list" && (
              <TextArea
                required
                label={t("lesson.items")}
                hint={t("courses.perLine")}
                rows={4}
                defaultValue={(b.items ?? []).join("\n")}
                onChange={(e) => edit({ items: e.target.value.split("\n").map((x) => x.trim()).filter(Boolean) })}
                {...words}
              />
            )}
          </div>
        );
      })}
      <div>
        <Button onClick={() => set([...blocks, { type: "text", text: "", items: [], upload_id: null }])}>{t("lesson.add")}</Button>
      </div>
    </div>
  );
}

function QuizFields({ body, step, onChange, onStep }: { body: BodyOf<"quiz">; step: Step; onChange: (body: Body) => void; onStep: (part: Partial<Step>) => void }) {
  const { t } = useI18n();
  const banks = useBanks();
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <SelectField label={t("courses.bank")} value={step.bank_id ?? ""} onChange={(e) => onStep({ bank_id: e.target.value || null })}>
        <option value="">{t("courses.choose")}</option>
        {banks.data?.map((b) => (
          <option key={b.id} value={b.id}>
            {b.title} ({b.count})
          </option>
        ))}
      </SelectField>
      <TextField type="number" min={0} max={500} label={t("quizEdit.draw")} hint={t("quizEdit.drawHint")} value={body.draw ?? 0} onChange={(e) => onChange({ ...body, draw: Number(e.target.value) })} />
      <TextField type="number" min={0} max={20} label={t("quizEdit.attempts")} hint={t("quizEdit.attemptsHint")} value={body.attempts ?? 0} onChange={(e) => onChange({ ...body, attempts: Number(e.target.value) })} />
      <TextField type="number" min={0} max={100} label={t("quizEdit.pass")} value={body.pass_percent ?? 70} onChange={(e) => onChange({ ...body, pass_percent: Number(e.target.value) })} />
      <SelectField label={t("quizEdit.answers")} value={body.answers ?? "when_done"} onChange={(e) => onChange({ ...body, answers: ANSWERS.find((x) => x === e.target.value) ?? "never" })}>
        {ANSWERS.map((x) => (
          <option key={x} value={x}>
            {t(`quizEdit.${x}`)}
          </option>
        ))}
      </SelectField>
      <SelectField
        label={t("quizEdit.measures")}
        hint={t("quizEdit.measuresHint")}
        value={body.measures ?? ""}
        onChange={(e) => onChange({ ...body, measures: e.target.value === "before" || e.target.value === "after" ? e.target.value : "" })}
      >
        <option value="">{t("quizEdit.measures.none")}</option>
        <option value="before">{t("quizEdit.measures.before")}</option>
        <option value="after">{t("quizEdit.measures.after")}</option>
      </SelectField>
      <Check label={t("quizEdit.shuffle")} checked={body.shuffle ?? true} onChange={(e) => onChange({ ...body, shuffle: e.target.checked })} />
    </div>
  );
}

function VideoFields({ body, step, language, onChange, onStep }: { body: BodyOf<"video">; step: Step; language: string; onChange: (body: Body) => void; onStep: (part: Partial<Step>) => void }) {
  const { t } = useI18n();
  const videos = useVideos();
  const questions = body.questions ?? [];
  const set = (next: typeof questions) => onChange({ ...body, questions: next });
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField label={t("kind.video")} value={step.video_id ?? ""} onChange={(e) => onStep({ video_id: e.target.value || null })}>
          <option value="">{t("courses.choose")}</option>
          {videos.data?.map((v) => (
            <option key={v.id} value={v.id}>
              {v.title} ({v.status === "ready" ? clock(v.seconds) : named(t, "files", v.status)})
            </option>
          ))}
        </SelectField>
        <TextField type="number" min={0} max={100} label={t("videoEdit.percent")} value={body.watch_percent ?? 90} onChange={(e) => onChange({ ...body, watch_percent: Number(e.target.value) })} />
      </div>
      {questions.map((q, i) => {
        const name = t("banks.question", { n: i + 1 });
        return (
          <div key={i} className="grid gap-3 border-s-4 border-line ps-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <TextField type="number" min={0} step="any" label={t("videoEdit.at", { name })} value={q.at} onChange={(e) => set(questions.map((x, j) => (i === j ? { ...x, at: Number(e.target.value) } : x)))} />
              <RowTools name={name} first last onRemove={() => set(questions.filter((_, j) => j !== i))} />
            </div>
            <QuestionEditor question={q} language={language} onChange={(next) => set(questions.map((x, j) => (i === j ? next : x)))} />
          </div>
        );
      })}
      <div>
        <Button onClick={() => set([...questions, { ...newQuestion(), at: 0 }])}>{t("videoEdit.add")}</Button>
      </div>
    </div>
  );
}

function AssignmentFields({ body, language, onChange }: { body: BodyOf<"assignment">; language: string; onChange: (body: Body) => void }) {
  const { t } = useI18n();
  const rubric = body.rubric ?? [];
  const words = { lang: language, dir: direction(language) };
  const set = (next: typeof rubric) => onChange({ ...body, rubric: next });
  return (
    <div className="grid gap-4">
      <TextArea maxLength={5000} rows={4} label={t("workEdit.instructions")} value={body.instructions ?? ""} onChange={(e) => onChange({ ...body, instructions: e.target.value })} {...words} />
      <fieldset className="grid gap-3">
        <legend className="font-semibold">{t("workEdit.rubric")}</legend>
        {rubric.map((c, i) => {
          const name = t("workEdit.criterion", { n: i + 1 });
          return (
            <div key={i} className="flex flex-wrap items-end gap-3">
              <div className="min-w-52 grow">
                <TextField required maxLength={300} label={name} value={c.title} onChange={(e) => set(rubric.map((x, j) => (i === j ? { ...x, title: e.target.value } : x)))} {...words} />
              </div>
              <div className="w-28">
                <TextField type="number" min={1} max={100} label={t("banks.points")} value={c.points} onChange={(e) => set(rubric.map((x, j) => (i === j ? { ...x, points: Number(e.target.value) } : x)))} />
              </div>
              <RowTools name={name} first last onRemove={() => set(rubric.filter((_, j) => j !== i))} />
            </div>
          );
        })}
        <div>
          <Button onClick={() => set([...rubric, { title: "", points: 5 }])}>{t("workEdit.add")}</Button>
        </div>
      </fieldset>
      <TextField type="number" min={0} max={100} label={t("quizEdit.pass")} value={body.pass_percent ?? 60} onChange={(e) => onChange({ ...body, pass_percent: Number(e.target.value) })} />
    </div>
  );
}

function StepFields({ step, language, onStep }: { step: Step; language: string; onStep: (part: Partial<Step>) => void }) {
  const { t } = useI18n();
  const guides = useCourseGuides();
  const packages = useCourseware();
  const { body } = step;
  const onChange = (next: Body) => onStep({ body: next });
  const words = { lang: language, dir: direction(language) };
  return (
    <div className="grid gap-4">
      <TextField required maxLength={200} label={t("courses.name")} value={step.title} onChange={(e) => onStep({ title: e.target.value })} {...words} />
      <div className="grid items-end gap-4 sm:grid-cols-2">
        <TextField type="number" min={0} max={1440} label={t("courses.minutes")} value={step.minutes ?? 0} onChange={(e) => onStep({ minutes: Number(e.target.value) })} />
        <Check label={t("courses.required")} checked={step.required ?? true} onChange={(e) => onStep({ required: e.target.checked })} />
      </div>
      {body.kind === "lesson" && <LessonFields body={body} language={language} onChange={onChange} />}
      {body.kind === "quiz" && <QuizFields body={body} step={step} onChange={onChange} onStep={onStep} />}
      {body.kind === "video" && <VideoFields body={body} step={step} language={language} onChange={onChange} onStep={onStep} />}
      {body.kind === "package" && (
        <SelectField label={t("kind.package")} value={step.courseware_id ?? ""} onChange={(e) => onStep({ courseware_id: e.target.value || null })}>
          <option value="">{t("courses.choose")}</option>
          {packages.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title} ({named(t, "files", p.status)})
            </option>
          ))}
        </SelectField>
      )}
      {body.kind === "link" && (
        <>
          <TextField type="url" required pattern="https://.*" maxLength={1000} dir="ltr" label={t("linkEdit.url")} hint={t("linkEdit.hint")} value={body.url} onChange={(e) => onChange({ ...body, url: e.target.value })} />
          <TextArea maxLength={2000} label={t("linkEdit.note")} value={body.note ?? ""} onChange={(e) => onChange({ ...body, note: e.target.value })} {...words} />
        </>
      )}
      {body.kind === "session" && (
        <TextArea maxLength={2000} label={t("training.note")} value={body.note ?? ""} onChange={(e) => onChange({ ...body, note: e.target.value })} {...words} />
      )}
      {body.kind === "assignment" && <AssignmentFields body={body} language={language} onChange={onChange} />}
      {(guides.data?.length ?? 0) + (step.guide_ids?.length ?? 0) > 0 && (
        <Picker
          label={t("courses.guides")}
          options={(guides.data ?? []).map((g) => ({ id: g.id, name: g.title, note: g.key }))}
          chosen={step.guide_ids ?? []}
          onChange={(guide_ids) => onStep({ guide_ids })}
        />
      )}
    </div>
  );
}

export function VersionEditor({ version, onDirty }: { version: Version; onDirty: (dirty: boolean) => void }) {
  const { t } = useI18n();
  const [start, setStart] = useState(() => draftOf(version));
  const [rowVersion, setRowVersion] = useState(version.row_version);
  const [draft, setDraft] = useState(start);
  const [open, setOpen] = useState<string | null>(null);
  const dirty = !same(draft, start);
  useUnsaved(dirty);
  const change = (part: Partial<typeof draft>) => {
    const next = { ...draft, ...part };
    setDraft(next);
    onDirty(!same(next, start));
  };
  const save = useChange<Schemas["CourseOut"]>((course) => {
    if (!course.draft) return;
    // The service trims text and gives keys to new steps, so go on from what it saved.
    const now = draftOf(course.draft);
    const at = draft.rows.findIndex((r) => r.id === open);
    setOpen(now.rows[at]?.id ?? null);
    setStart(now);
    setDraft(now);
    setRowVersion(course.draft.row_version);
    onDirty(false);
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (save.isPending) return;
    const { rows, ...rest } = draft;
    // Only what the service takes: a step as read has more fields than a step as written.
    const steps = rows.map(({ step: s }) => ({
      key: s.key ?? null,
      title: s.title,
      required: s.required ?? true,
      minutes: s.minutes ?? 0,
      guide_ids: s.guide_ids ?? [],
      courseware_id: s.courseware_id ?? null,
      video_id: s.video_id ?? null,
      bank_id: s.bank_id ?? null,
      body: s.body,
    }));
    save.mutate(() =>
      unwrap(client.PUT("/api/course-versions/{version_id}", { params: { path: { version_id: version.id } }, body: { ...rest, steps, row_version: rowVersion } })),
    );
  };
  const add = (kind: Body["kind"]) => {
    const row: Row = { id: crypto.randomUUID(), step: { key: null, title: "", body: EMPTY[kind], required: true, minutes: 0, guide_ids: [] } };
    change({ rows: [...draft.rows, row] });
    setOpen(row.id);
  };
  return (
    <form
      className="grid gap-5"
      onSubmit={submit}
      onInvalidCapture={(e) => {
        // A field that is hidden cannot show its message, so open its step first.
        const id = (e.target as HTMLElement).closest<HTMLElement>("[data-step]")?.dataset["step"];
        if (id && id !== open) setOpen(id);
      }}
    >
      <Panel title={t("courses.draft", { n: version.number })}>
        <TextField required maxLength={200} label={t("courses.name")} lang={draft.language} dir={direction(draft.language)} value={draft.title} onChange={(e) => change({ title: e.target.value })} />
        <TextArea maxLength={2000} label={t("courses.description")} lang={draft.language} dir={direction(draft.language)} value={draft.description} onChange={(e) => change({ description: e.target.value })} />
        <div className="grid items-end gap-4 sm:grid-cols-2">
          <LanguageSelect label={t("courses.language")} value={draft.language} onChange={(e) => change({ language: e.target.value })} />
          <Check label={t("courses.ordered")} checked={draft.ordered} onChange={(e) => change({ ordered: e.target.checked })} />
        </div>
      </Panel>
      <Panel title={t("courses.steps")}>
        {draft.rows.length === 0 && <p>{t("courses.noSteps")}</p>}
        <ol className="divide-y divide-line">
          {draft.rows.map((r, i) => {
            const name = r.step.title || t("courses.step", { n: i + 1 });
            const shown = open === r.id;
            return (
              <li key={r.id} data-step={r.id} className="grid gap-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <button type="button" aria-expanded={shown} onClick={() => setOpen(shown ? null : r.id)} className="min-h-11 grow text-start">
                    <span className="font-semibold underline underline-offset-4">
                      <bdi>{i + 1}</bdi>. <span lang={draft.language}>{name}</span>
                    </span>{" "}
                    <span className="text-muted">{t(`kind.${r.step.body.kind}`)}</span>
                  </button>
                  <RowTools
                    name={name}
                    first={i === 0}
                    last={i === draft.rows.length - 1}
                    onMove={(by) => change({ rows: moved(draft.rows, i, by) })}
                    onRemove={() => change({ rows: draft.rows.filter((x) => x.id !== r.id) })}
                  />
                </div>
                <div hidden={!shown}>
                  <StepFields
                    step={r.step}
                    language={draft.language}
                    onStep={(part) => change({ rows: draft.rows.map((x) => (x.id === r.id ? { ...x, step: { ...x.step, ...part } } : x)) })}
                  />
                </div>
              </li>
            );
          })}
        </ol>
        <div role="group" aria-label={t("courses.addStep")} className="grid gap-2">
          <p className="font-semibold">{t("courses.addStep")}</p>
          <div className="flex flex-wrap gap-2">
            {KINDS.map((k) => (
              <Button key={k} onClick={() => add(k)}>
                {t(`kind.${k}`)}
              </Button>
            ))}
          </div>
        </div>
      </Panel>
      <ErrorNotice error={save.error} />
      {save.isSuccess && !dirty && <Notice kind="done">{t("app.saved")}</Notice>}
      <div>
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("courses.saveDraft")}
        </Button>
      </div>
    </form>
  );
}
