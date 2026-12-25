import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Table, Tag, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day, month as monthName } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { lastMonths, save as saveFile } from "@/lib/save";
import type { Project } from "./data";

type Sheet = Schemas["TimesheetOut"];
type Entry = Schemas["HoursOut"];

function EntryDialog({ project, sheet, of, onClose }: { project: Project; sheet: Sheet; of: Entry | null; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { day: v["day"] ?? "", hours: Number(v["hours"]), task_id: v["task"] || null, note: v["note"] ?? "" };
    if (save.isPending) return;
    save.mutate(() =>
      of
        ? unwrap(client.PUT("/api/hours/{entry_id}", { params: { path: { entry_id: of.id } }, body: { ...body, row_version: of.row_version } }))
        : unwrap(client.POST("/api/projects/{project_id}/hours", { params: { path: { project_id: project.id } }, body })),
    );
  };
  // An old entry keeps its day, even when a new one could not be written for it any more.
  const earliest = of && of.day < sheet.earliest ? of.day : sheet.earliest;
  return (
    <Dialog title={of ? t("hours.changeNamed", { day: day(of.day, "en"), n: of.hours }) : t("hours.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="day" type="date" label={t("hours.day")} defaultValue={of?.day ?? sheet.today} min={earliest} max={sheet.today} required />
        <TextField name="hours" type="number" inputMode="decimal" label={t("hours.count")} hint={t("hours.countHint")} defaultValue={of?.hours} min={0.25} max={24} step={0.25} required />
        <SelectField name="task" label={t("hours.task")} defaultValue={of?.task_id ?? ""}>
          <option value="">{t("hours.project")}</option>
          {project.deliverables
            .filter((d) => d.tasks.length > 0)
            .map((d) => (
              <optgroup key={d.id} label={d.title}>
                {d.tasks.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.title}
                  </option>
                ))}
              </optgroup>
            ))}
        </SelectField>
        <TextField name="note" label={t("hours.note")} defaultValue={of?.note} maxLength={500} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(of ? "app.save" : "hours.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Close({ project, sheet }: { project: Project; sheet: Sheet }) {
  const { t } = useI18n();
  const save = useChange<unknown>();
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = { day: formValues(e.currentTarget)["closed"] || null, row_version: project.row_version };
    if (!save.isPending) save.mutate(() => unwrap(client.POST("/api/projects/{project_id}/hours/close", { params: { path: { project_id: project.id } }, body })));
  };
  return (
    <Panel title={t("hours.close")}>
      <form className="grid max-w-prose gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
        <TextField name="closed" type="date" label={t("hours.closeDay")} hint={t("hours.closeHelp")} defaultValue={sheet.closed_on ?? ""} max={sheet.today} />
        <div>
          <Button type="submit" busy={save.isPending}>
            {t("hours.closeSave")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function Spent({ tasks, other }: { tasks: Schemas["SpentOnTask"][]; other: number }) {
  const { t } = useI18n();
  return (
    <Panel title={t("hours.spent")}>
      {tasks.length === 0 ? (
        <p>{t("hours.noneSpent")}</p>
      ) : (
        <Table
          caption={t("hours.spent")}
          rows={tasks}
          rowKey={(x) => x.task_id}
          columns={[
            {
              label: t("hours.task"),
              cell: (x) => (
                <>
                  <span className="font-semibold">{x.task}</span> <span className="text-sm text-muted">{x.deliverable}</span>
                </>
              ),
            },
            { label: t("hours.estimated"), cell: (x) => <span className="tabular-nums">{x.estimated ?? t("studio.none")}</span> },
            {
              label: t("hours.spentN"),
              cell: (x) => (
                <span className="inline-flex flex-wrap gap-2 tabular-nums">
                  {x.spent}
                  {x.estimated !== null && x.spent > x.estimated && <Tag kind="strong">{t("hours.over")}</Tag>}
                </span>
              ),
            },
          ]}
        />
      )}
      {other > 0 && <p>{t("hours.other", { n: other })}</p>}
    </Panel>
  );
}

export function Hours({ project }: { project: Project }) {
  const { t } = useI18n();
  const key = useKeys();
  const [months] = useState(() => lastMonths(24));
  const [month, setMonth] = useState(months[0] ?? "");
  const [open, setOpen] = useState<Entry | "add" | null>(null);
  const change = useChange<unknown>();
  const path = { project_id: project.id };
  const found = useQuery({
    queryKey: key("projects", project.id, "hours", month),
    queryFn: ({ signal }) => unwrap(client.GET("/api/projects/{project_id}/hours", { params: { path, query: { month } }, signal })),
  });
  const file = useMutation({
    mutationFn: async () => saveFile(`hours-${project.code}-${month}.csv`, await unwrap(client.POST("/api/projects/{project_id}/hours/export", { params: { path }, body: { month }, parseAs: "blob" }))),
  });
  const sheet = found.data;
  const team = sheet?.tasks != null;
  const said = (x: Entry) => ({ day: day(x.day, "en"), n: x.hours });
  const title = t(team ? "hours.all" : "hours.mine");
  return (
    <>
      <Panel title={title}>
        <p className="max-w-prose">{t("hours.help")}</p>
        <div className="flex flex-wrap items-end gap-3">
          <SelectField label={t("hours.month")} value={month} onChange={(e) => setMonth(e.target.value)}>
            {months.map((m) => (
              <option key={m} value={m}>
                {monthName(`${m}-01`, "en")}
              </option>
            ))}
          </SelectField>
          {sheet && (
            <Button kind="primary" onClick={() => setOpen("add")}>
              {t("hours.add")}
            </Button>
          )}
          {team && (
            <Button busy={file.isPending} onClick={() => file.mutate()}>
              {t("hours.download")}
            </Button>
          )}
        </div>
        <ErrorNotice error={change.error ?? file.error} />
        {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
        {found.isPending && <Loading />}
        {sheet?.closed_on && <Notice>{t("hours.closedOn", { day: day(sheet.closed_on, "en") })}</Notice>}
        {sheet?.entries.length === 0 && <p>{t("hours.none")}</p>}
        {sheet && sheet.entries.length > 0 && (
          <>
            <Table
              caption={title}
              rows={sheet.entries}
              rowKey={(x) => x.id}
              columns={[
                { label: t("hours.day"), cell: (x) => day(x.day, "en") },
                ...(team ? [{ label: t("hours.person"), cell: (x: Entry) => x.by ?? t("messages.somebody") }] : []),
                { label: t("hours.count"), cell: (x) => <span className="tabular-nums">{x.hours}</span> },
                {
                  label: t("hours.task"),
                  cell: (x) => (
                    <>
                      <span>{x.task ?? t("hours.project")}</span>
                      {x.note && <span className="block text-sm text-muted">{x.note}</span>}
                    </>
                  ),
                },
                ...(sheet.entries.some((x) => x.may_change) ? [{
                  label: t("orgs.actions"),
                  cell: (x: Entry) =>
                    x.may_change && (
                      <span className="flex flex-wrap gap-2">
                        <Button aria-label={t("hours.changeNamed", said(x))} onClick={() => setOpen(x)}>
                          {t("hours.change")}
                        </Button>
                        <Button
                          aria-label={t("hours.removeNamed", said(x))}
                          onClick={() => {
                            if (confirm(t("hours.removeSure", said(x)))) {
                              change.mutate(() => unwrap(client.DELETE("/api/hours/{entry_id}", { params: { path: { entry_id: x.id }, query: { row_version: x.row_version } } })));
                            }
                          }}
                        >
                          {t("assets.remove")}
                        </Button>
                      </span>
                    ),
                }] : []),
              ]}
            />
            <p className="font-semibold">{t("hours.sum", { n: sheet.entries.reduce((sum, x) => sum + x.hours, 0) })}</p>
          </>
        )}
      </Panel>
      {sheet?.tasks && <Spent tasks={sheet.tasks} other={sheet.other ?? 0} />}
      {sheet && team && <Close key={sheet.closed_on} project={project} sheet={sheet} />}
      {sheet && open && <EntryDialog project={project} sheet={sheet} of={open === "add" ? null : open} onClose={() => setOpen(null)} />}
    </>
  );
}
