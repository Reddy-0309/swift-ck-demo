import { CircleAlert, CircleCheck, CircleDashed, CirclePlay, Eye, TriangleAlert, Undo2 } from "lucide-react";
import { useState } from "react";
import { Button, Dialog, ErrorNotice, Tag, TextArea, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { useI18n } from "@/lib/i18n";
import type { Task } from "./data";

type Step = Schemas["TaskMove"]["step"];

// The words say it. The icon and the colour only help to scan a list.
const LOOK = {
  done: [CircleCheck, "border-safe", "text-safe"],
  overdue: [CircleAlert, "border-danger", "text-danger"],
  review: [Eye, "border-review", "text-review"],
  rework: [Undo2, "border-review", "text-review"],
  risk: [TriangleAlert, "border-warning bg-warning", "text-ink"],
  doing: [CirclePlay, "border-mandatory", "text-mandatory"],
  todo: [CircleDashed, "border-control", "text-muted"],
} as const;

export function TaskStatus({ task }: { task: Task }) {
  const { t } = useI18n();
  const [Icon, edge, ink] = LOOK[task.status as keyof typeof LOOK];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-sm border px-2 text-sm font-semibold ${edge} ${ink}`}>
      <Icon aria-hidden size={16} />
      {named(t, "taskStatus", task.status)}
    </span>
  );
}

export function TaskNumbers({ task }: { task: Task }) {
  const { t } = useI18n();
  return (
    <>
      {["high", "urgent"].includes(task.priority) && !task.done && <Tag kind="strong">{named(t, "priority", task.priority)}</Tag>}
      {task.hours !== null && <span>{t("tasks.hoursN", { n: task.hours })}</span>}
      {!task.done && task.waits_for.length > 0 && <span>{t("needs.waits", { tasks: task.waits_for.join(", ") })}</span>}
      {task.too_early && <Tag kind="bad">{t("needs.early")}</Tag>}
      {task.progress > 0 && !task.done && <span>{t("tasks.progressN", { n: task.progress })}</span>}
    </>
  );
}

/** "start" means something else to a person who already works on it. */
const START: Record<string, string> = { held: "resume", review: "takeBack", doing: "save", rework: "save" };
const MAIN: Step[] = ["send", "approve", "finish"];

function UpdateDialog({ task, onClose }: { task: Task; onClose: () => void }) {
  const { t } = useI18n();
  const [progress, setProgress] = useState(String(task.progress));
  const [note, setNote] = useState("");
  const change = useChange<unknown>(onClose);
  const percent = Number(progress);
  const valid = progress !== "" && Number.isInteger(percent) && percent >= 0 && percent <= 100;
  const go = (step: Step) =>
    change.mutate(() =>
      unwrap(
        client.POST("/api/project-tasks/{task_id}/steps", {
          params: { path: { task_id: task.id } },
          body: { step, progress: percent, note, row_version: task.row_version },
        }),
      ),
    );
  return (
    <Dialog title={task.title} onClose={onClose}>
      <div className="grid gap-4">
        <ErrorNotice error={change.error} />
        <p>
          <TaskStatus task={task} />
        </p>
        {!task.done && (
          <>
            <TextField label={t("tasks.progress")} type="number" min={0} max={100} value={progress} onChange={(e) => setProgress(e.target.value)} />
            <TextArea label={t("tasks.note")} {...(task.steps.includes("return") ? { hint: t("tasks.noteHint") } : {})} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
          </>
        )}
        <div className="flex flex-wrap gap-2">
          {task.steps.map((s) => (
            <Button key={s} kind={MAIN.includes(s) ? "primary" : "plain"} disabled={change.isPending || !valid || (s === "return" && !note.trim())} onClick={() => go(s)}>
              {named(t, "taskStep", s === "start" ? (START[task.state] ?? s) : s)}
            </Button>
          ))}
        </div>
      </div>
    </Dialog>
  );
}

export function TaskUpdate({ task }: { task: Task }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button className="whitespace-nowrap" aria-label={t("tasks.updateNamed", { name: task.title })} onClick={() => setOpen(true)}>
        {t("tasks.update")}
      </Button>
      {open && <UpdateDialog task={task} onClose={() => setOpen(false)} />}
    </>
  );
}
