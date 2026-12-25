import { useState, type SyntheticEvent } from "react";
import { Button, Check, Dialog, ErrorNotice, Notice } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Project, Task } from "./data";

const MOST = 20;

/** Which tasks of the project have to be finished before this one. */
export function NeedsDialog({ project, task, onClose }: { project: Project; task: Task; onClose: () => void }) {
  const { t } = useI18n();
  const [tooMany, setTooMany] = useState(false);
  const save = useChange<unknown>(onClose);
  const items = project.deliverables.map((d) => ({ ...d, tasks: d.tasks.filter((x) => x.id !== task.id) })).filter((d) => d.tasks.length > 0);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const needs = ticked(e.currentTarget, "needs");
    setTooMany(needs.length > MOST);
    if (needs.length > MOST || save.isPending) return;
    save.mutate(() => unwrap(client.PUT("/api/project-tasks/{task_id}/needs", { params: { path: { task_id: task.id } }, body: { needs, row_version: task.row_version } })));
  };
  return (
    <Dialog title={t("needs.title", { name: task.title })} onClose={onClose}>
      {items.length === 0 ? (
        <Notice>{t("needs.alone")}</Notice>
      ) : (
        <form className="grid gap-4" onSubmit={submit}>
          <ErrorNotice error={save.error} />
          {tooMany && <Notice kind="error">{t("needs.tooMany")}</Notice>}
          <p>{t("needs.help")}</p>
          {items.map((d) => (
            <fieldset key={d.id}>
              <legend className="font-semibold">{d.title}</legend>
              {d.tasks.map((x) => (
                <Check key={x.id} name="needs" value={x.id} label={x.done ? `${x.title} (${t("projects.done")})` : x.title} defaultChecked={task.needs.includes(x.id)} />
              ))}
            </fieldset>
          ))}
          <div>
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("app.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
