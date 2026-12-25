import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Dialog, ErrorNotice, Loading, Notice, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { day } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import type { Task } from "./data";

const TYPES = ".pdf,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.webp";
/** 0.1 for a small file, because "0 MB" looks like an empty one. */
const megabytes = (size: number) => Math.max(0.1, Math.round(size / 100_000) / 10);

function FilesDialog({ task, active, onClose }: { task: Task; active: boolean; onClose: () => void }) {
  const { t } = useI18n();
  const key = useKeys();
  const [round, setRound] = useState(0);
  const path = { task_id: task.id };
  const list = useQuery({
    queryKey: key("projects", "task-files", task.id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/project-tasks/{task_id}/files", { params: { path }, signal })),
  });
  const add = useChange<unknown>(() => setRound((n) => n + 1));
  const take = useChange<unknown>();
  // The link works for a few minutes only, so it is asked for when somebody wants the file.
  const fetched = useMutation({
    mutationFn: async (id: string) => location.assign((await unwrap(client.GET("/api/task-files/{file_id}", { params: { path: { file_id: id } } }))).url),
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const file = new FormData(e.currentTarget).get("file");
    if (!(file instanceof File) || add.isPending) return;
    add.mutate(async () => unwrap(client.POST("/api/project-tasks/{task_id}/files", { params: { path }, body: { upload_id: await upload("task", file) } })));
  };
  return (
    <Dialog title={t("files.title", { name: task.title })} onClose={onClose}>
      <div className="grid gap-4">
        <ErrorNotice error={take.error ?? fetched.error} />
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <p>{t("files.none")}</p>}
        <ul className="divide-y divide-line">
          {list.data?.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div className="min-w-0">
                <p className="break-words font-semibold">{f.name}</p>
                <p className="text-sm text-muted">{t("files.about", { size: megabytes(f.size), by: f.by ?? t("messages.somebody"), day: day(f.at, "en") })}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button aria-label={t("files.downloadNamed", { name: f.name })} onClick={() => fetched.mutate(f.id)}>
                  {t("files.download")}
                </Button>
                {f.may_remove && active && (
                  <Button
                    aria-label={t("files.takeNamed", { name: f.name })}
                    onClick={() => {
                      if (confirm(t("files.takeSure", { name: f.name }))) take.mutate(() => unwrap(client.DELETE("/api/task-files/{file_id}", { params: { path: { file_id: f.id } } })));
                    }}
                  >
                    {t("files.take")}
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {active && (
          <form key={round} className="grid gap-4 border-t border-line pt-4" onSubmit={submit}>
            <ErrorNotice error={add.error} />
            <TextField name="file" type="file" accept={TYPES} label={t("files.choose")} hint={t("files.hint")} required />
            {add.isPending && <Notice>{t("studio.uploading")}</Notice>}
            <div>
              <Button type="submit" kind="primary" busy={add.isPending}>
                {t("files.add")}
              </Button>
            </div>
          </form>
        )}
      </div>
    </Dialog>
  );
}

export function TaskFiles({ task, active }: { task: Task; active: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button className="whitespace-nowrap" aria-label={t("files.buttonNamed", { n: task.files, name: task.title })} onClick={() => setOpen(true)}>
        {t("files.button", { n: task.files })}
      </Button>
      {open && <FilesDialog task={task} active={active} onClose={() => setOpen(false)} />}
    </>
  );
}
