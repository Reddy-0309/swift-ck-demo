import { useState } from "react";
import type { ReactNode } from "react";
import { api } from "../../lib/api";
import { uploadInPieces, type Purpose } from "../../lib/upload";
import {
  lessonProblem,
  newId,
  quizProblem,
  sizeLabel,
  swapped,
  type Block,
  type Course,
  type QuizConfig,
  type QuizQuestion,
  type Step,
  type EditableKind,
} from "../../lib/lms";
import type { ContextCodeRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../icons";
import { Button, ErrorNotice, Field, Modal, Notice } from "../kit";

// ---------------------------------------------------------------- linking steps to guides

export function GuideLinker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const tasks = useQuery(() => api.get<ContextCodeRow[]>("/context-codes"), []);
  const rows = (tasks.data ?? []).filter((r) => r.kind === "task");
  if (rows.length === 0) return null;
  return (
    <fieldset className="lx-linker">
      <legend>Approved guides this step teaches</legend>
      <p className="muted small">Learners see these next to the step, so they know which guide to open on the job.</p>
      <div className="lx-checks">
        {rows.map((r) => (
          <label key={r.code}>
            <input
              type="checkbox"
              checked={value.includes(r.code)}
              onChange={() => onChange(value.includes(r.code) ? value.filter((x) => x !== r.code) : [...value, r.code])}
            />
            {r.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

// ---------------------------------------------------------------- lesson

const BLOCK_LABEL: Record<Block["type"], string> = { heading: "Heading", text: "Paragraph", list: "List", callout: "Call-out", video: "Video" };

function blankBlock(type: Block["type"]): Block {
  if (type === "list") return { type, items: [""] };
  if (type === "video") return { type, url: "", caption: "" };
  return { type, text: "" };
}

export function LessonEditor({ blocks, onChange }: { blocks: Block[]; onChange: (b: Block[]) => void }) {
  const set = (i: number, b: Block) => onChange(blocks.map((x, n) => (n === i ? b : x)));
  const move = (i: number, d: -1 | 1) => onChange(swapped(blocks, i, i + d));
  return (
    <div className="stack">
      {blocks.map((b, i) => (
        <div key={i} className="lx-block">
          <div className="lx-block-head">
            <strong className="small">{BLOCK_LABEL[b.type]}</strong>
            <span className="row" style={{ gap: 2 }}>
              <button type="button" className="icon-btn" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
                <Icon name="chevronDown" size={16} className="flip" />
              </button>
              <button type="button" className="icon-btn" aria-label="Move down" disabled={i === blocks.length - 1} onClick={() => move(i, 1)}>
                <Icon name="chevronDown" size={16} />
              </button>
              <button type="button" className="icon-btn" aria-label="Remove block" onClick={() => onChange(blocks.filter((_, n) => n !== i))}>
                <Icon name="trash" size={16} />
              </button>
            </span>
          </div>
          {(b.type === "heading" || b.type === "text" || b.type === "callout") && (
            <textarea
              rows={b.type === "heading" ? 1 : 3}
              value={b.text}
              aria-label={BLOCK_LABEL[b.type]}
              onChange={(e) => set(i, { ...b, text: e.target.value })}
            />
          )}
          {b.type === "list" && (
            <textarea
              rows={4}
              value={b.items.join("\n")}
              aria-label="List items, one per line"
              placeholder="One item per line"
              onChange={(e) => set(i, { ...b, items: e.target.value.split("\n") })}
            />
          )}
          {b.type === "video" && (
            <div className="stack-sm">
              <input value={b.url} placeholder="https://… (YouTube, Vimeo or a video file)" aria-label="Video address" onChange={(e) => set(i, { ...b, url: e.target.value })} />
              <input value={b.caption ?? ""} placeholder="Caption (optional)" aria-label="Caption" onChange={(e) => set(i, { ...b, caption: e.target.value })} />
            </div>
          )}
        </div>
      ))}
      <div className="row wrap">
        <span className="muted small">Add</span>
        {(Object.keys(BLOCK_LABEL) as Block["type"][]).map((t) => (
          <Button key={t} variant="secondary" size="sm" onClick={() => onChange([...blocks, blankBlock(t)])}>
            {BLOCK_LABEL[t]}
          </Button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- quiz

function blankQuestion(): QuizQuestion {
  return {
    id: newId("q"),
    prompt: "",
    options: [
      { id: newId("o"), text: "" },
      { id: newId("o"), text: "" },
    ],
    correct: [],
    explanation: "",
  };
}

export function QuizEditor({ config, onChange }: { config: QuizConfig; onChange: (c: QuizConfig) => void }) {
  const qs = config.questions;
  const setQ = (i: number, q: QuizQuestion) => onChange({ ...config, questions: qs.map((x, n) => (n === i ? q : x)) });
  return (
    <div className="stack">
      <div className="grid-2">
        <Field label="Pass mark (%)" hint="Leave blank to use the course pass mark.">
          <input
            type="number"
            min={1}
            max={100}
            value={config.pass_mark ?? ""}
            onChange={(e) => onChange({ ...config, pass_mark: e.target.value ? Number(e.target.value) : undefined })}
          />
        </Field>
        <Field label="Attempts allowed" hint="Leave blank for no limit.">
          <input
            type="number"
            min={1}
            max={20}
            value={config.max_tries ?? ""}
            onChange={(e) => onChange({ ...config, max_tries: e.target.value ? Number(e.target.value) : undefined })}
          />
        </Field>
      </div>
      {qs.map((q, i) => (
        <div key={q.id} className="lx-block">
          <div className="lx-block-head">
            <strong className="small">Question {i + 1}</strong>
            <button type="button" className="icon-btn" aria-label={`Remove question ${i + 1}`} onClick={() => onChange({ ...config, questions: qs.filter((_, n) => n !== i) })}>
              <Icon name="trash" size={16} />
            </button>
          </div>
          <textarea rows={2} value={q.prompt} aria-label={`Question ${i + 1}`} placeholder="Ask the question" onChange={(e) => setQ(i, { ...q, prompt: e.target.value })} />
          <p className="muted small" style={{ margin: "8px 0 4px" }}>
            Answers. Tick every right answer.
          </p>
          {q.options.map((o, n) => (
            <div key={o.id} className="lx-answer">
              <input
                type="checkbox"
                aria-label={`Answer ${n + 1} is right`}
                checked={q.correct.includes(o.id)}
                onChange={() => setQ(i, { ...q, correct: q.correct.includes(o.id) ? q.correct.filter((c) => c !== o.id) : [...q.correct, o.id] })}
              />
              <input
                value={o.text}
                aria-label={`Answer ${n + 1}`}
                placeholder={`Answer ${n + 1}`}
                onChange={(e) => setQ(i, { ...q, options: q.options.map((x) => (x.id === o.id ? { ...x, text: e.target.value } : x)) })}
              />
              <button
                type="button"
                className="icon-btn"
                aria-label={`Remove answer ${n + 1}`}
                disabled={q.options.length <= 2}
                onClick={() => setQ(i, { ...q, options: q.options.filter((x) => x.id !== o.id), correct: q.correct.filter((c) => c !== o.id) })}
              >
                <Icon name="x" size={14} />
              </button>
            </div>
          ))}
          <div className="row" style={{ marginTop: 6 }}>
            <Button variant="ghost" size="sm" icon="plus" disabled={q.options.length >= 8} onClick={() => setQ(i, { ...q, options: [...q.options, { id: newId("o"), text: "" }] })}>
              Add an answer
            </Button>
          </div>
          <input
            style={{ marginTop: 8 }}
            value={q.explanation ?? ""}
            aria-label={`Explanation for question ${i + 1}`}
            placeholder="Why this is right (shown after answering)"
            onChange={(e) => setQ(i, { ...q, explanation: e.target.value })}
          />
        </div>
      ))}
      <div>
        <Button variant="secondary" size="sm" icon="plus" onClick={() => onChange({ ...config, questions: [...qs, blankQuestion()] })}>
          Add a question
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- the step dialog

interface StepDialogProps {
  course: Course;
  kind: EditableKind;
  step?: Step;
  onClose: () => void;
  onSaved: (course: Course) => void;
}

const DEFAULT_LESSON: Block[] = [
  { type: "heading", text: "" },
  { type: "text", text: "" },
];

export function StepDialog({ course, kind, step, onClose, onSaved }: StepDialogProps) {
  const cfg = (step?.config ?? {}) as Record<string, unknown>;
  const [title, setTitle] = useState(step?.title ?? "");
  const [minutes, setMinutes] = useState(step?.minutes ?? (kind === "quiz" ? 5 : 10));
  const [required, setRequired] = useState(step?.required ?? true);
  const [tasks, setTasks] = useState<string[]>(step?.task_ids ?? []);
  const [blocks, setBlocks] = useState<Block[]>((cfg.blocks as Block[] | undefined) ?? DEFAULT_LESSON);
  const [quiz, setQuiz] = useState<QuizConfig>({
    questions: (cfg.questions as QuizQuestion[] | undefined) ?? [],
    pass_mark: cfg.pass_mark as number | undefined,
    max_tries: cfg.max_tries as number | undefined,
  });
  const [url, setUrl] = useState((cfg.url as string | undefined) ?? "");
  const [note, setNote] = useState((cfg.note as string | undefined) ?? "");
  const action = useAction<Course>();

  const config =
    kind === "lesson" ? { blocks } : kind === "quiz" ? { ...quiz, pass_mark: quiz.pass_mark || undefined, max_tries: quiz.max_tries || undefined } : { url, note };
  const problem =
    !title.trim() ? "Give the step a title."
    : kind === "lesson" ? lessonProblem(blocks)
    : kind === "quiz" ? quizProblem(quiz.questions)
    : !/^https?:\/\//i.test(url.trim()) ? "Enter a web address that starts with https://"
    : null;

  const save = () =>
    void action.run(
      () => {
        const body = { title: title.trim(), minutes, required, config, task_ids: tasks };
        return step
          ? api.patch<Course>(`/lms/items/${step.id}`, body)
          : api.post<Course>(`/lms/courses/${course.id}/items`, { ...body, kind });
      },
      (c) => {
        onSaved(c);
        onClose();
      },
    );

  const heading = { lesson: "lesson", quiz: "quiz", link: "link or video" }[kind];
  return (
    <Modal
      open
      wide
      title={`${step ? "Edit" : "Add a"} ${heading}`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button busy={action.busy} disabled={!!problem} title={problem ?? undefined} onClick={save}>
            {step ? "Save changes" : "Add to course"}
          </Button>
        </>
      }
    >
      <div className="stack">
        <div className="grid-2">
          <Field label="Title">
            <input value={title} onChange={(e) => setTitle(e.target.value)} autoFocus />
          </Field>
          <Field label="Minutes">
            <input type="number" min={0} max={600} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
          </Field>
        </div>
        {kind === "lesson" && <LessonEditor blocks={blocks} onChange={setBlocks} />}
        {kind === "quiz" && <QuizEditor config={quiz} onChange={setQuiz} />}
        {kind === "link" && (
          <>
            <Field label="Web address" hint="A page, a YouTube or Vimeo video, or a video file. Videos play inside the course.">
              <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" />
            </Field>
            <Field label="Note for learners (optional)">
              <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
            </Field>
          </>
        )}
        <label className="check">
          <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} />
          Required to finish the course
        </label>
        <GuideLinker value={tasks} onChange={setTasks} />
        {problem && title.trim() && <Notice tone="warn">{problem}</Notice>}
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- package upload

/** Shared by the package and video dialogs: choose a file, send it in pieces, show progress. */
function UploadDialog({
  course,
  purpose,
  heading,
  intro,
  accept,
  fileLabel,
  fileHint,
  titleHint,
  maxBytes,
  onClose,
  onSaved,
}: {
  course: Course;
  purpose: Purpose;
  heading: string;
  intro: string;
  accept: string;
  fileLabel: string;
  fileHint: string;
  titleHint: string;
  maxBytes: number;
  onClose: () => void;
  onSaved: (c: Course, added: number) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [minutes, setMinutes] = useState(purpose === "video" ? 5 : 15);
  const [progress, setProgress] = useState<number | null>(null);
  const action = useAction<Course>();
  const tooBig = !!file && file.size > maxBytes;
  const upload = () => {
    if (!file) return;
    const before = course.items.length;
    void action.run(
      () => uploadInPieces<Course>({ file, purpose, courseId: course.id, title: title.trim(), minutes, onProgress: setProgress }),
      (c) => {
        onSaved(c, c.items.length - before);
        onClose();
      },
    );
  };
  const sending = action.busy && progress !== null && progress < 1;
  return (
    <Modal
      open
      title={heading}
      onClose={action.busy ? () => undefined : onClose}
      footer={
        <>
          <Button variant="secondary" disabled={action.busy} onClick={onClose}>
            Cancel
          </Button>
          <Button busy={action.busy} disabled={!file || tooBig} onClick={upload}>
            {sending ? `Uploading ${Math.round((progress ?? 0) * 100)}%` : action.busy ? "Processing…" : "Upload"}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p className="muted" style={{ margin: 0 }}>
          {intro}
        </p>
        <Field label={fileLabel} hint={fileHint}>
          <input
            type="file"
            accept={accept}
            disabled={action.busy}
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setProgress(null);
            }}
          />
        </Field>
        {file && (
          <p className="muted small" style={{ margin: 0 }}>
            {file.name} · {sizeLabel(file.size)}
            {tooBig && ` — over the ${sizeLabel(maxBytes)} limit`}
          </p>
        )}
        {progress !== null && (
          <progress className="lx-upload" max={1} value={progress} aria-label="Upload progress">
            {Math.round(progress * 100)}%
          </progress>
        )}
        <div className="grid-2">
          <Field label="Title" hint={titleHint}>
            <input value={title} onChange={(e) => setTitle(e.target.value)} disabled={action.busy} />
          </Field>
          <Field label="Minutes">
            <input type="number" min={0} max={600} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} disabled={action.busy} />
          </Field>
        </div>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024;

export function PackageDialog({ course, onClose, onSaved }: { course: Course; onClose: () => void; onSaved: (c: Course, added: number) => void }) {
  return (
    <UploadDialog
      course={course}
      purpose="package"
      heading="Upload a SCORM, xAPI or cmi5 package"
      intro="Upload the .zip your authoring tool exported. SCORM 1.2, SCORM 2004, xAPI (Tin Can) and cmi5 are recognised automatically. A package with several lessons becomes one step for each."
      accept=".zip,application/zip"
      fileLabel="Package file (.zip)"
      fileHint="The manifest (imsmanifest.xml, tincan.xml or cmi5.xml) must be at the top of the zip, not inside a folder. Up to 200 MB."
      titleHint="Leave blank to use the name in the package."
      maxBytes={MAX_UPLOAD_BYTES}
      onClose={onClose}
      onSaved={onSaved}
    />
  );
}

export function VideoDialog({ course, onClose, onSaved }: { course: Course; onClose: () => void; onSaved: (c: Course, added: number) => void }) {
  return (
    <UploadDialog
      course={course}
      purpose="video"
      heading="Upload a video"
      intro="The video is stored with the course and plays in the learner's browser. It counts as done when they have watched nearly all of it."
      accept="video/mp4,video/webm,video/quicktime,.mp4,.m4v,.webm,.mov"
      fileLabel="Video file"
      fileHint="MP4 (H.264) plays everywhere. WebM and MOV also work. Up to 200 MB."
      titleHint="Leave blank to use the file name."
      maxBytes={MAX_UPLOAD_BYTES}
      onClose={onClose}
      onSaved={onSaved}
    />
  );
}

export function Hint({ children }: { children: ReactNode }) {
  return <p className="muted small">{children}</p>;
}
