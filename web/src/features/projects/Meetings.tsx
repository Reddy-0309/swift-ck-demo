import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day, wallTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Project } from "./data";
import { CrewField } from "./parts";

type Meeting = Schemas["MeetingOut"];

function Words({ of }: { of: Schemas["ClientMeeting"] }) {
  const { t } = useI18n();
  return (
    <>
      <p className="text-sm text-muted">
        {day(of.held_on, "en")}
        {of.present && `. ${t("meetings.there", { names: of.present })}`}
      </p>
      <p className="max-w-prose whitespace-pre-line break-words">{of.notes}</p>
    </>
  );
}

function MeetingDialog({ project, of, onClose }: { project: Project; of: Meeting | null; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const [today] = useState(() => wallTime(Date.now(), project.timezone).slice(0, 10));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { title: v["title"] ?? "", held_on: v["day"] ?? "", present: v["present"] ?? "", notes: v["notes"] ?? "" };
    if (save.isPending) return;
    save.mutate(() =>
      of
        ? unwrap(client.PUT("/api/meetings/{meeting_id}", { params: { path: { meeting_id: of.id } }, body: { ...body, row_version: of.row_version } }))
        : unwrap(client.POST("/api/projects/{project_id}/meetings", { params: { path: { project_id: project.id } }, body })),
    );
  };
  return (
    <Dialog title={of ? t("meetings.changeNamed", { name: of.title }) : t("meetings.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("meetings.title")} defaultValue={of?.title} required maxLength={200} />
        <TextField name="day" type="date" label={t("meetings.day")} defaultValue={of?.held_on ?? today} max={today} required />
        <TextField name="present" label={t("meetings.present")} defaultValue={of?.present} maxLength={1000} />
        <TextArea name="notes" label={t("meetings.notes")} defaultValue={of?.notes} required rows={5} maxLength={20000} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("meetings.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function TaskFromMeeting({ project, of, onClose }: { project: Project; of: Meeting; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const item = project.deliverables.find((d) => d.id === v["item"]);
    if (!item || save.isPending) return;
    const body = {
      title: v["title"] ?? "", deliverable_id: item.id, stage_id: item.stage_id, owner_ref: v["owner"] || null, due_on: v["due"] || null, required: false,
      priority: "normal" as const,
    };
    save.mutate(() => unwrap(client.POST("/api/meetings/{meeting_id}/tasks", { params: { path: { meeting_id: of.id } }, body })));
  };
  return (
    <Dialog title={t("meetings.addTaskNamed", { name: of.title })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("tasks.title")} required maxLength={300} />
        <SelectField name="item" label={t("projects.deliverable")} required>
          {project.deliverables.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title}
            </option>
          ))}
        </SelectField>
        <CrewField name="owner" label={t("tasks.owner")} crew={project.crew} now={null} nowName={null} />
        <TextField name="due" type="date" label={t("tasks.due")} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("meetings.addTask")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Meetings({ project, manage }: { project: Project; manage: boolean }) {
  const { t } = useI18n();
  const key = useKeys();
  const [open, setOpen] = useState<{ kind: "write" | "task"; of: Meeting | null } | null>(null);
  const share = useChange<unknown>();
  const list = useQuery({
    queryKey: key("projects", project.id, "meetings"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/projects/{project_id}/meetings", { params: { path: { project_id: project.id } }, signal })),
  });
  return (
    <Panel title={t("projects.meetings")}>
      <div>
        <Button kind="primary" onClick={() => setOpen({ kind: "write", of: null })}>
          {t("meetings.add")}
        </Button>
      </div>
      <ErrorNotice error={share.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("meetings.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((m) => (
          <li key={m.id} className="grid gap-2 py-4">
            <div className="flex flex-wrap items-center gap-x-3">
              <h3 className="font-semibold">{m.title}</h3>
              <Tag kind={m.shared_at ? "strong" : "plain"}>{t(m.shared_at ? "meetings.shared" : "meetings.internal")}</Tag>
            </div>
            <Words of={m} />
            <p className="text-sm text-muted">
              {t("meetings.by", { by: m.by ?? t("messages.somebody") })}
              {m.shared_at && `. ${t("meetings.sharedOn", { day: day(m.shared_at, "en") })}`}
            </p>
            {m.tasks.length > 0 && (
              <div>
                <p className="font-semibold">{t("meetings.tasks")}</p>
                <ul className="ms-5 list-disc">
                  {m.tasks.map((x) => (
                    <li key={x.id}>
                      {[x.title, x.owner, x.due_on && t("projects.dueOn", { day: day(x.due_on, "en") }), x.done && t("projects.done")].filter(Boolean).join(", ")}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              {m.may_change && (
                <>
                  <Button aria-label={t("meetings.changeNamed", { name: m.title })} onClick={() => setOpen({ kind: "write", of: m })}>
                    {t("meetings.change")}
                  </Button>
                  <Button
                    aria-label={t("meetings.shareNamed", { name: m.title })}
                    disabled={share.isPending}
                    onClick={() => {
                      if (confirm(t("meetings.shareSure", { name: m.title }))) {
                        share.mutate(() => unwrap(client.POST("/api/meetings/{meeting_id}/share", { params: { path: { meeting_id: m.id }, query: { row_version: m.row_version } } })));
                      }
                    }}
                  >
                    {t("meetings.share")}
                  </Button>
                </>
              )}
              {manage && project.state === "active" && project.deliverables.length > 0 && (
                <Button aria-label={t("meetings.addTaskNamed", { name: m.title })} onClick={() => setOpen({ kind: "task", of: m })}>
                  {t("meetings.addTask")}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {open?.kind === "write" && <MeetingDialog project={project} of={open.of} onClose={() => setOpen(null)} />}
      {open?.kind === "task" && open.of && <TaskFromMeeting project={project} of={open.of} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

/** What the team shared. Tasks and the writer stay with the team. */
export function ClientMeetings({ projectId }: { projectId: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const list = useQuery({
    queryKey: key("projects", projectId, "meetings", "client"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/client/projects/{project_id}/meetings", { params: { path: { project_id: projectId } }, signal })),
  });
  return (
    <Panel title={t("projects.meetings")}>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("meetings.none")}</Notice>}
      <ul className="divide-y divide-line">
        {list.data?.map((m) => (
          <li key={m.id} className="grid gap-2 py-4">
            <h3 className="font-semibold">{m.title}</h3>
            <Words of={m} />
          </li>
        ))}
      </ul>
    </Panel>
  );
}
