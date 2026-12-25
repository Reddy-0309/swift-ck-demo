import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { moved, RowTools, useView, Views } from "@/features/courses/parts";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { CONTENT_LANGUAGES, named } from "@/lib/content";
import { dateTime, day, dayIn } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Board, MoveDialog } from "./Board";
import { Changes } from "./Changes";
import { KINDS, useProject, type Deliverable, type Project } from "./data";
import { Calendar } from "./Intake";
import { Hours } from "./Hours";
import { Lessons } from "./Lessons";
import { Meetings } from "./Meetings";
import { Messages } from "./Messages";
import { Facts } from "./parts";
import { Start } from "./Start";
import { Timeline } from "./Timeline";

function DeliverableList({ project, onMove }: { project: Project; onMove: ((item: Deliverable) => void) | undefined }) {
  const { t } = useI18n();
  const stage = (id: string) => project.stages.find((s) => s.id === id)?.title ?? "";
  return (
    <Table
      caption={t("projects.deliverables")}
      rows={project.deliverables}
      rowKey={(d) => d.id}
      columns={[
        {
          label: t("projects.deliverable"),
          cell: (d) => (
            <>
              <Link to={`/projects/${project.id}/items/${d.id}`} className="font-semibold">
                {d.title}
              </Link>{" "}
              <span className="text-muted">{named(t, "deliverable", d.kind)}</span>
            </>
          ),
        },
        { label: t("projects.stage"), cell: (d) => stage(d.stage_id) },
        { label: t("projects.due"), cell: (d) => (d.finished_at ? t("projects.done") : dayIn(d.due_at, project.timezone, "en")) },
        { label: t("projects.status"), cell: (d) => <Facts item={d} /> },
        ...(onMove
          ? [
              {
                label: t("orgs.actions"),
                cell: (d: Deliverable) => (
                  <Button aria-label={t("board.moveNamed", { name: d.title })} onClick={() => onMove(d)}>
                    {t("board.move")}
                  </Button>
                ),
              },
            ]
          : []),
      ]}
    />
  );
}

function AddDeliverable({ project, onClose }: { project: Project; onClose: () => void }) {
  const { t } = useI18n();
  const add = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { title: v["title"] ?? "", kind: KINDS.find((k) => k === v["kind"]) ?? ("course" as const) };
    if (!add.isPending) add.mutate(() => unwrap(client.POST("/api/projects/{project_id}/deliverables", { params: { path: { project_id: project.id } }, body })));
  };
  return (
    <Dialog title={t("projects.addDeliverable")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error} />
        <TextField name="title" label={t("intake.title")} required maxLength={200} />
        <SelectField name="kind" label={t("projects.kind")}>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {t(`deliverable.${k}`)}
            </option>
          ))}
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("projects.addDeliverable")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

type Draft = Omit<Project["stages"][number], "id"> & { id: string | null; row: string };
const GATES = ["none", "client", "release"] as const;

function Stages({ project }: { project: Project }) {
  const { t } = useI18n();
  const [stages, setStages] = useState<Draft[]>(() => project.stages.map((s) => ({ ...s, row: s.id })));
  const save = useChange<unknown>();
  const used = new Set(project.deliverables.map((d) => d.stage_id));
  const set = (at: number, change: Partial<Draft>) => setStages((now) => now.map((s, i) => (i === at ? { ...s, ...change } : s)));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = {
      row_version: project.row_version,
      stages: stages.map((s) => ({ id: s.id, title: s.title, days: s.days, rounds: s.rounds, gate: GATES.find((g) => g === s.gate) ?? ("none" as const) })),
    };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/projects/{project_id}/stages", { params: { path: { project_id: project.id } }, body })));
  };
  return (
    <form className="grid gap-4" onSubmit={submit}>
      <p>{t("stages.help")}</p>
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <ol className="grid gap-4">
        {stages.map((s, i) => (
          <li key={s.row} className="grid gap-3 border-t border-line pt-4 lg:grid-cols-[1fr_7rem_14rem_8rem_auto] lg:items-end">
            <TextField label={t("stages.name", { n: i + 1 })} value={s.title} required maxLength={120} onChange={(e) => set(i, { title: e.target.value })} />
            <TextField type="number" min={0} max={400} label={t("stages.days")} value={s.days} onChange={(e) => set(i, { days: Number(e.target.value) })} />
            <SelectField label={t("stages.gate")} value={s.gate} disabled={used.has(s.row)} onChange={(e) => set(i, { gate: e.target.value })}>
              {GATES.map((g) => (
                <option key={g} value={g}>
                  {t(`gate.${g}`)}
                </option>
              ))}
            </SelectField>
            <TextField type="number" min={0} max={20} label={t("stages.rounds")} value={s.rounds} onChange={(e) => set(i, { rounds: Number(e.target.value) })} />
            <RowTools name={s.title} first={i === 0} last={i === stages.length - 1} onMove={(by) => setStages(moved(stages, i, by))} onRemove={() => setStages(stages.filter((_, n) => n !== i))} />
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-3">
        <Button onClick={() => setStages([...stages, { id: null, row: crypto.randomUUID(), title: "", days: 1, gate: "none", rounds: 0 }])}>{t("stages.add")}</Button>
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("stages.save")}
        </Button>
      </div>
    </form>
  );
}

function Settings({ project }: { project: Project }) {
  const { t } = useI18n();
  const [calendar, setCalendar] = useState<Parameters<typeof Calendar>[0]["value"]>({
    timezone: project.timezone, workdays: project.workdays, day_starts: project.day_starts, day_ends: project.day_ends, holidays: project.holidays,
  });
  const save = useChange<unknown>();
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = {
      title: v["title"] ?? "", goal: v["goal"] ?? "", audience: v["audience"] ?? "", launch_on: v["launch"] || null,
      state: (["active", "on_hold", "closed"] as const).find((x) => x === v["state"]) ?? ("active" as const),
      manager_ref: v["manager"] ?? project.manager_ref, retainer_hours: Number(v["retainer"] ?? 0),
      ...calendar, timezone: calendar.timezone ?? project.timezone, row_version: project.row_version,
    };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/projects/{project_id}", { params: { path: { project_id: project.id } }, body })));
  };
  const managers = project.crew.filter((c) => c.roles.includes("project_manager") || c.ref === project.manager_ref);
  return (
    <form className="grid gap-4" onSubmit={submit}>
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <TextField name="title" label={t("intake.title")} defaultValue={project.title} required maxLength={200} />
      <TextArea name="goal" label={t("intake.goal")} defaultValue={project.goal} required maxLength={2000} />
      <TextArea name="audience" label={t("intake.audience")} defaultValue={project.audience} required maxLength={1000} />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField name="state" label={t("projects.status")} defaultValue={project.state}>
          {["active", "on_hold", "closed"].map((x) => (
            <option key={x} value={x}>
              {named(t, "projectState", x)}
            </option>
          ))}
        </SelectField>
        <SelectField name="manager" label={t("projects.manager")} defaultValue={project.manager_ref}>
          {managers.length === 0 && <option value={project.manager_ref}>{project.manager ?? t("studio.none")}</option>}
          {managers.map((c) => (
            <option key={c.ref} value={c.ref}>
              {c.name}
            </option>
          ))}
        </SelectField>
        <TextField name="launch" type="date" label={t("intake.launch")} defaultValue={project.launch_on ?? ""} />
        <TextField name="retainer" type="number" min={0} max={10000} label={t("projects.retainer")} hint={t("projects.retainerHint")} defaultValue={project.retainer_hours} />
      </div>
      <Calendar value={calendar} onChange={(change) => setCalendar((now) => ({ ...now, ...change }))} />
      <div>
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("app.save")}
        </Button>
      </div>
    </form>
  );
}

function History({ project }: { project: Project }) {
  const { t } = useI18n();
  const key = useKeys();
  const list = useQuery({
    queryKey: key("projects", project.id, "history"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/projects/{project_id}/history", { params: { path: { project_id: project.id } }, signal })),
  });
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  return (
    <ol className="divide-y divide-line">
      {list.data.map((e) => {
        const details = Object.entries(e.details).filter(([, v]) => v !== null && v !== "");
        return (
          <li key={e.id} className="py-3">
            <p>
              <span className="font-semibold">{named(t, "event", e.kind)}</span>
              {e.deliverable && `: ${e.deliverable}`}
            </p>
            {details.length > 0 && (
              <p className="text-sm">{details.map(([k, v]) => `${k.replaceAll("_", " ")}: ${Array.isArray(v) ? v.join(", ") : String(v)}`).join("; ")}</p>
            )}
            {e.note && <p className="border-s-4 border-control ps-3">{e.note}</p>}
            <p className="text-sm text-muted">{t("projects.savedBy", { by: e.by ?? t("audit.system"), when: dateTime(e.at, "en") })}</p>
          </li>
        );
      })}
    </ol>
  );
}

const VIEWS = ["board", "list", "timeline", "messages", "meetings", "hours", "lessons", "changes", "plan", "history"] as const;

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { projectId = "" } = useParams();
  const view = useView(VIEWS);
  const found = useProject(projectId);
  const [moving, setMoving] = useState<Deliverable | null>(null);
  const [adding, setAdding] = useState(false);
  const project = found.data;
  if (!project) {
    return (
      <Page title={t("nav.projects")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  const manage = can("project.manage");
  // An administrator comes only to decide about the start. The work itself belongs to the team.
  const team = manage || (["storyboard.edit", "qa.signoff", "media.produce"] as const).some(can);
  const move = can("milestone.manage") && project.state === "active" ? setMoving : undefined;
  return (
    <Page title={project.title} actions={manage && project.state === "active" && <Button onClick={() => setAdding(true)}>{t("projects.addDeliverable")}</Button>}>
      <p className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Link to="/projects">{t("nav.projects")}</Link>
        <bdi className="font-semibold">{project.code}</bdi>
        <span>
          {t("projects.launch")} {project.launch_on ? day(project.launch_on, "en") : t("projects.noLaunch")}
        </span>
        <span>{project.languages.map((l) => CONTENT_LANGUAGES[l] ?? l).join(", ")}</span>
        {project.state !== "active" && <Tag kind="strong">{named(t, "projectState", project.state)}</Tag>}
        {project.late && <Tag kind="bad">{t("projects.late")}</Tag>}
        {project.progress !== null && <span>{t("tasks.projectProgress", { n: project.progress })}</span>}
        {project.progress !== null && project.unestimated > 0 && <span className="text-muted">{t("tasks.unestimated", { n: project.unestimated })}</span>}
      </p>
      <Start key={project.row_version} project={project} />
      {team && (
        <Views
          label={t("projects.parts")}
          now={view}
          views={[["board", "projects.board"], ["list", "projects.list"], ["timeline", "projects.timeline"], ["messages", "projects.messages"], ["meetings", "projects.meetings"], ["hours", "projects.hours"], ["lessons", "projects.lessons"], ["changes", "projects.changes"], ...(manage ? ([["plan", "projects.plan"]] as const) : []), ["history", "projects.history"]]}
        />
      )}
      {team && view === "board" && <Board project={project} onMove={move} />}
      {team && view === "list" && (
        <Panel title={t("projects.deliverables")}>
          <DeliverableList project={project} onMove={move} />
        </Panel>
      )}
      {team && view === "timeline" && <Timeline project={project} />}
      {team && view === "messages" && <Messages project={project} />}
      {team && view === "meetings" && <Meetings project={project} manage={manage} />}
      {team && view === "hours" && <Hours project={project} />}
      {team && view === "lessons" && <Lessons projectId={project.id} />}
      {team && view === "changes" && <Changes projectId={project.id} deliverables={project.deliverables} side="staff" />}
      {view === "plan" && manage && (
        <>
          <Panel title={t("projects.stages")}>
            <Stages key={`stages-${project.row_version}`} project={project} />
          </Panel>
          <Panel title={t("projects.settings")}>
            <Settings key={`settings-${project.row_version}`} project={project} />
          </Panel>
        </>
      )}
      {(!team || view === "history") && (
        <Panel title={t("projects.history")}>
          <History project={project} />
        </Panel>
      )}
      {moving && <MoveDialog project={project} item={project.deliverables.find((d) => d.id === moving.id) ?? moving} onClose={() => setMoving(null)} />}
      {adding && <AddDeliverable project={project} onClose={() => setAdding(false)} />}
    </Page>
  );
}
