import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useCourses, useCourseware, useStaffCourse, useVideos } from "@/features/courses/data";
import { useChange, useGuide, useGuides } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime, day, dayIn } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { MoveDialog } from "./Board";
import { useBuilds, useProject, type Deliverable, type Project, type Task } from "./data";
import { Blockers, Facts } from "./parts";
import { TaskNumbers, TaskStatus, TaskUpdate } from "./task";

const PRIORITIES = ["low", "normal", "high", "urgent"] as const;

function CrewField({ name, label, hint, crew, now, nowName }: { name: string; label: string; hint?: string; crew: Project["crew"]; now: string | null | undefined; nowName: string | null | undefined }) {
  const { t } = useI18n();
  return (
    <SelectField name={name} label={label} {...(hint ? { hint } : {})} defaultValue={now ?? ""}>
      <option value="">{t("studio.none")}</option>
      {now && !crew.some((c) => c.ref === now) && <option value={now}>{nowName}</option>}
      {crew.map((c) => (
        <option key={c.ref} value={c.ref}>
          {c.name}
        </option>
      ))}
    </SelectField>
  );
}

function TaskDialog({ project, item, task, onClose }: { project: Project; item: Deliverable; task?: Task; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = {
      title: v["title"] ?? "", stage_id: v["stage"] ?? item.stage_id, owner_ref: v["owner"] || null, due_on: v["due"] || null,
      reviewer_ref: v["reviewer"] || null, starts_on: v["starts"] || null, hours: v["hours"] ? Number(v["hours"]) : null,
      priority: PRIORITIES.find((p) => p === v["priority"]) ?? "normal",
      required: ticked(e.currentTarget, "required").length > 0,
    };
    if (save.isPending) return;
    save.mutate(() =>
      task
        ? unwrap(client.PUT("/api/project-tasks/{task_id}", { params: { path: { task_id: task.id } }, body: { ...body, row_version: task.row_version } }))
        : unwrap(client.POST("/api/deliverables/{deliverable_id}/tasks", { params: { path: { deliverable_id: item.id } }, body })),
    );
  };
  return (
    <Dialog title={task ? task.title : t("tasks.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("tasks.title")} defaultValue={task?.title} required maxLength={300} />
        <SelectField name="stage" label={t("projects.stage")} defaultValue={task?.stage_id ?? item.stage_id}>
          {project.stages.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </SelectField>
        <CrewField name="owner" label={t("tasks.owner")} crew={project.crew} now={task?.owner_ref} nowName={task?.owner} />
        <CrewField name="reviewer" label={t("tasks.reviewer")} hint={t("tasks.reviewerHint")} crew={project.crew} now={task?.reviewer_ref} nowName={task?.reviewer} />
        <SelectField name="priority" label={t("tasks.priority")} defaultValue={task?.priority ?? "normal"}>
          {PRIORITIES.map((p) => (
            <option key={p} value={p}>
              {named(t, "priority", p)}
            </option>
          ))}
        </SelectField>
        <TextField name="starts" type="date" label={t("tasks.starts")} defaultValue={task?.starts_on ?? ""} />
        <TextField name="due" type="date" label={t("tasks.due")} defaultValue={task?.due_on ?? ""} />
        <TextField name="hours" type="number" inputMode="decimal" min={0} max={1000} step={0.25} label={t("tasks.hours")} defaultValue={task?.hours ?? ""} />
        <Check name="required" label={t("tasks.required")} hint={t("tasks.requiredHint")} defaultChecked={task?.required ?? true} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(task ? "app.save" : "tasks.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Tasks({ project, item, manage }: { project: Project; item: Deliverable; manage: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<Task | "add" | null>(null);
  const change = useChange<unknown>();
  const going = project.state === "active";
  const here = project.stages.findIndex((s) => s.id === item.stage_id);
  return (
    <Panel title={t("tasks.heading")}>
      <ErrorNotice error={change.error} />
      {project.stages.map((s, i) => {
        const tasks = item.tasks.filter((x) => x.stage_id === s.id);
        if (!tasks.length) return null;
        return (
          <details key={s.id} open={i === here || tasks.some((x) => x.overdue)}>
            <summary className="min-h-11 cursor-pointer py-2 font-semibold">
              {s.title}: {t("projects.of", { n: tasks.filter((x) => x.done).length, all: tasks.length })}
            </summary>
            <ul className="divide-y divide-line">
              {tasks.map((x) => (
                <li key={x.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-1">
                  <div className="min-w-0">
                    {x.reviewer_ref ? (
                      <p className="py-2 ps-8 font-semibold">{x.title}</p>
                    ) : (
                      <Check
                        label={x.title}
                        checked={x.done}
                        disabled={!going || change.isPending}
                        onChange={(e) => {
                          const done = e.target.checked;
                          change.mutate(() => unwrap(client.PUT("/api/project-tasks/{task_id}/done", { params: { path: { task_id: x.id } }, body: { done } })));
                        }}
                      />
                    )}
                    <p className="ms-8 flex flex-wrap gap-x-3 text-sm text-muted">
                      <TaskStatus task={x} />
                      {x.owner && <span>{x.owner}</span>}
                      {x.reviewer && !x.done && <span>{t("tasks.reviewedBy", { by: x.reviewer })}</span>}
                      <TaskNumbers task={x} />
                      {x.due_on && <span>{t("projects.dueOn", { day: day(x.due_on, "en") })}</span>}
                      {!x.required && <span>{t("tasks.optional")}</span>}
                      {x.done_by && <span>{t("tasks.doneBy", { by: x.done_by })}</span>}
                    </p>
                  </div>
                  {going && (
                    <div className="flex flex-wrap gap-2">
                      <TaskUpdate task={x} />
                      {manage && (
                        <>
                          <Button aria-label={t("tasks.changeNamed", { name: x.title })} onClick={() => setOpen(x)}>
                            {t("tasks.change")}
                          </Button>
                          <Button
                            aria-label={t("courses.remove", { name: x.title })}
                            onClick={() => {
                              if (confirm(t("tasks.removeSure", { name: x.title }))) {
                                change.mutate(() => unwrap(client.DELETE("/api/project-tasks/{task_id}", { params: { path: { task_id: x.id } } })));
                              }
                            }}
                          >
                            {t("assets.remove")}
                          </Button>
                        </>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </details>
        );
      })}
      {item.tasks.length === 0 && <p>{t("tasks.none")}</p>}
      {manage && going && (
        <div>
          <Button onClick={() => setOpen("add")}>{t("tasks.add")}</Button>
        </div>
      )}
      {open && <TaskDialog project={project} item={item} {...(open === "add" ? {} : { task: open })} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

type SceneDraft = Required<Schemas["SceneIn"]> & { row: string };
const emptyScene = (): SceneDraft => ({ row: crypto.randomUUID(), title: "", screen: "", visual: "", narration: "" });

function Storyboard({ scenes, onChange }: { scenes: SceneDraft[]; onChange: (scenes: SceneDraft[]) => void }) {
  const { t } = useI18n();
  const set = (at: number, change: Partial<SceneDraft>) => onChange(scenes.map((s, i) => (i === at ? { ...s, ...change } : s)));
  return (
    <ol className="grid gap-4">
      {scenes.map((s, i) => (
        <li key={s.row}>
          <fieldset className="grid gap-3 border-t border-line pt-3">
            <legend className="font-semibold">{t("review.scene", { n: i + 1 })}</legend>
            <TextField label={t("scene.title")} value={s.title} required maxLength={200} onChange={(e) => set(i, { title: e.target.value })} />
            <TextArea label={t("scene.screen")} value={s.screen} maxLength={5000} onChange={(e) => set(i, { screen: e.target.value })} />
            <TextArea label={t("scene.visual")} value={s.visual} maxLength={2000} onChange={(e) => set(i, { visual: e.target.value })} />
            <TextArea label={t("scene.narration")} value={s.narration} maxLength={5000} onChange={(e) => set(i, { narration: e.target.value })} />
            {scenes.length > 1 && (
              <div>
                <Button onClick={() => onChange(scenes.filter((_, n) => n !== i))}>{t("scene.remove", { n: i + 1 })}</Button>
              </div>
            )}
          </fieldset>
        </li>
      ))}
      <li>
        <Button disabled={scenes.length >= 300} onClick={() => onChange([...scenes, emptyScene()])}>
          {t("scene.add")}
        </Button>
      </li>
    </ol>
  );
}

function Pick({ rows, label, empty }: { rows: { id: string; name: string }[] | undefined; label: string; empty: string }) {
  const { t } = useI18n();
  if (!rows) return <Loading />;
  if (!rows.length) return <Notice>{empty}</Notice>;
  return (
    <SelectField name="target" label={label} required>
      <option value="">{t("intake.choose")}</option>
      {rows.map((r) => (
        <option key={r.id} value={r.id}>
          {r.name}
        </option>
      ))}
    </SelectField>
  );
}

function Films() {
  const { t } = useI18n();
  const list = useVideos();
  if (list.error) return <ErrorNotice error={list.error} />;
  return <Pick rows={list.data?.filter((v) => v.status === "ready").map((v) => ({ id: v.id, name: v.title }))} label={t("build.video")} empty={t("builds.noVideo")} />;
}

function Lives() {
  const { t } = useI18n();
  const list = useCourseware();
  if (list.error) return <ErrorNotice error={list.error} />;
  return <Pick rows={list.data?.filter((v) => v.status === "ready").map((v) => ({ id: v.id, name: v.title }))} label={t("build.live")} empty={t("builds.noLive")} />;
}

function CourseVersions({ id }: { id: string }) {
  const { t } = useI18n();
  const found = useStaffCourse(id);
  if (found.error) return <ErrorNotice error={found.error} />;
  const versions = found.data && [found.data.draft, found.data.published].filter((v) => v !== null);
  return <Pick rows={versions?.map((v) => ({ id: v.id, name: t("builds.version", { title: v.title, n: v.number, state: named(t, "state", v.state) }) }))} label={t("build.course")} empty={t("studio.none")} />;
}

function GuideVersions({ id }: { id: string }) {
  const { t } = useI18n();
  const found = useGuide(id);
  if (found.error) return <ErrorNotice error={found.error} />;
  return <Pick rows={found.data?.versions.map((v) => ({ id: v.id, name: t("builds.version", { title: v.title, n: v.number, state: named(t, "state", v.state) }) }))} label={t("build.guide")} empty={t("studio.none")} />;
}

type BuildKind = Schemas["BuildNew"]["kind"];

function NewBuild({ item, crew, last, onClose }: { item: Deliverable; crew: Project["crew"]; last: string | null; onClose: () => void }) {
  const { t } = useI18n();
  const { can } = useMe();
  const navigate = useNavigate();
  const kinds: BuildKind[] = ["storyboard", "pdf"];
  if (item.kind === "application") kinds.unshift("app");
  else if (["course.manage", "media.produce", "project.manage"].some(can)) kinds.push("video", "live");
  if (item.course_id && can("course.manage")) kinds.unshift("course");
  if (item.guide_id && can("knowledge.read")) kinds.unshift("guide");
  const [kind, setKind] = useState<BuildKind>(kinds[0] ?? "storyboard");
  const [scenes, setScenes] = useState<SceneDraft[]>(() => [emptyScene()]);
  const add = useChange<Schemas["Made"]>((made) => void navigate(`/builds/${made.id}`));
  const copy = useChange<Schemas["StaffBuild"]>((b) => {
    const text = (s: (typeof b.scenes)[number], kind: string) => s.lines.find((l) => l.kind === kind)?.text ?? "";
    setScenes(b.scenes.map((s) => ({ row: s.key, title: s.title, screen: text(s, "screen"), visual: text(s, "visual"), narration: text(s, "narration") })));
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    const app = kind === "app" ? { address: v["address"] ?? "", version: v["version"] ?? "", made_with: ticked(e.currentTarget, "made_with") } : {};
    if (add.isPending) return;
    add.mutate(async () => {
      const target_id = kind === "pdf" && file instanceof File ? await upload("review", file) : (v["target"] ?? null);
      const body = {
        kind, note: v["note"] ?? "", internal_note: v["internal"] ?? "", target_id: kind === "storyboard" || kind === "app" ? null : target_id, ...app,
        scenes: kind === "storyboard" ? scenes.map(({ title, screen, visual, narration }) => ({ title, screen, visual, narration })) : [],
      };
      return unwrap(client.POST("/api/deliverables/{deliverable_id}/builds", { params: { path: { deliverable_id: item.id } }, body }));
    });
  };
  return (
    <Dialog wide={kind === "storyboard"} title={t("builds.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error ?? copy.error} />
        <SelectField label={t("builds.kind")} value={kind} onChange={(e) => setKind(kinds.find((k) => k === e.target.value) ?? "storyboard")}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {t(`build.${k}`)}
            </option>
          ))}
        </SelectField>
        {kind === "storyboard" && (
          <>
            {last && (
              <div>
                <Button busy={copy.isPending} onClick={() => copy.mutate(() => unwrap(client.GET("/api/builds/{build_id}", { params: { path: { build_id: last } } })))}>
                  {t("builds.copyLast")}
                </Button>
              </div>
            )}
            <Storyboard scenes={scenes} onChange={setScenes} />
          </>
        )}
        {kind === "pdf" && <TextField name="file" type="file" accept=".pdf" label={t("studio.file")} hint={t("builds.pdfHint")} required />}
        {kind === "app" && (
          <>
            <TextField name="address" type="url" pattern="https://[^\s@?#]+" label={t("app.address")} hint={t("app.addressHint")} required maxLength={500} />
            <TextField name="version" label={t("app.version")} hint={t("app.versionHint")} required maxLength={60} />
            <fieldset>
              <legend className="font-semibold">{t("app.madeWith")}</legend>
              <p className="text-sm text-muted">{t("app.madeWithHelp")}</p>
              {crew.map((c) => (
                <Check key={c.ref} name="made_with" value={c.ref} label={c.name} />
              ))}
            </fieldset>
          </>
        )}
        {kind === "video" && <Films />}
        {kind === "live" && <Lives />}
        {kind === "course" && item.course_id && <CourseVersions id={item.course_id} />}
        {kind === "guide" && item.guide_id && <GuideVersions id={item.guide_id} />}
        <TextArea name="note" label={t("builds.note")} hint={t("builds.noteHint")} maxLength={2000} />
        <TextArea name="internal" label={t("builds.internalNote")} hint={t("review.internalHint")} maxLength={2000} />
        {add.isPending && kind === "pdf" && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("builds.new")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Builds({ item, crew, going }: { item: Deliverable; crew: Project["crew"]; going: boolean }) {
  const { t } = useI18n();
  const list = useBuilds(item.id);
  const [adding, setAdding] = useState(false);
  return (
    <Panel title={t("builds.heading")}>
      <p className="max-w-prose">{t("builds.help")}</p>
      {going && (
        <div>
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("builds.new")}
          </Button>
        </div>
      )}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("builds.none")}</p>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("builds.heading")}
          rows={list.data}
          rowKey={(b) => b.id}
          columns={[
            {
              label: t("builds.build"),
              cell: (b) => (
                <Link to={`/builds/${b.id}`} className="font-semibold">
                  {t("builds.number", { n: b.number })}, {named(t, "build", b.kind)}
                </Link>
              ),
            },
            { label: t("studio.updated"), cell: (b) => dateTime(b.created_at, "en") },
            {
              label: t("projects.status"),
              cell: (b) => (
                <span className="flex flex-wrap gap-2">
                  {b.status !== "ready" && <Tag kind={b.status === "failed" ? "bad" : "plain"}>{t(b.status === "failed" ? "state.failed" : "builds.beingMade")}</Tag>}
                  <Tag>{t(b.shared_at ? "builds.shared" : "builds.private")}</Tag>
                  {b.sign_offs.map((s, i) => (
                    <Tag key={i} kind={s.decision === "approved" ? "good" : "bad"}>
                      {named(t, "decision", `${s.kind}_${s.decision}`)}
                    </Tag>
                  ))}
                </span>
              ),
            },
          ]}
        />
      )}
      {adding && <NewBuild item={item} crew={crew} last={list.data?.find((b) => b.kind === "storyboard")?.id ?? null} onClose={() => setAdding(false)} />}
    </Panel>
  );
}

function CourseChoice({ value }: { value: string | null }) {
  const { t } = useI18n();
  const list = useCourses();
  if (list.error) return <ErrorNotice error={list.error} />;
  if (!list.data) return <Loading />;
  return (
    <SelectField name="course" label={t("items.course")} defaultValue={value ?? ""}>
      <option value="">{t("studio.none")}</option>
      {list.data.map((c) => (
        <option key={c.id} value={c.id}>
          {c.title} ({c.code})
        </option>
      ))}
    </SelectField>
  );
}

function GuideChoice({ value }: { value: string | null }) {
  const { t } = useI18n();
  const list = useGuides();
  if (list.error) return <ErrorNotice error={list.error} />;
  if (!list.data) return <Loading />;
  return (
    <SelectField name="guide" label={t("items.guide")} defaultValue={value ?? ""}>
      <option value="">{t("studio.none")}</option>
      {list.data.map((g) => (
        <option key={g.id} value={g.id}>
          {g.latest.title} ({g.key})
        </option>
      ))}
    </SelectField>
  );
}

function Details({ item, onClose }: { item: Deliverable; onClose: () => void }) {
  const { t } = useI18n();
  const { can } = useMe();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    // A list that this person may not see leaves the link as it is.
    const body = {
      title: v["title"] ?? "", row_version: item.row_version,
      course_id: v["course"] === undefined ? item.course_id : v["course"] || null,
      guide_id: v["guide"] === undefined ? item.guide_id : v["guide"] || null,
    };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/deliverables/{deliverable_id}", { params: { path: { deliverable_id: item.id } }, body })));
  };
  return (
    <Dialog title={t("items.details")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("intake.title")} defaultValue={item.title} required maxLength={200} />
        {can("course.manage") && <CourseChoice value={item.course_id} />}
        {can("knowledge.read") && <GuideChoice value={item.guide_id} />}
        <p className="text-muted">{t("items.linkHelp")}</p>
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { projectId = "", itemId = "" } = useParams();
  const found = useProject(projectId);
  const [open, setOpen] = useState<"move" | "details" | null>(null);
  const project = found.data;
  const item = project?.deliverables.find((d) => d.id === itemId);
  if (!project || !item) {
    return (
      <Page title={t("nav.projects")}>
        {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
        {found.isPending && <Loading />}
        {project && <Notice kind="error">{t("error.not_found")}</Notice>}
      </Page>
    );
  }
  const manage = can("project.manage");
  const going = project.state === "active";
  return (
    <Page
      title={item.title}
      actions={
        going && (
          <div className="flex flex-wrap gap-3">
            {can("milestone.manage") && (
              <Button kind="primary" onClick={() => setOpen("move")}>
                {t("board.move")}
              </Button>
            )}
            <Link className="btn" to={`/projects/${project.id}/items/${item.id}/tests`}>
              {t("quality.title")}
            </Link>
            {(manage || can("storyboard.edit")) && <Button onClick={() => setOpen("details")}>{t("items.details")}</Button>}
          </div>
        )
      }
    >
      <p className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Link to={`/projects/${project.id}`}>{project.title}</Link>
        <strong>{project.stages.find((s) => s.id === item.stage_id)?.title}</strong>
        <span>{item.finished_at ? t("projects.done") : t("projects.dueOn", { day: dayIn(item.due_at, project.timezone, "en") })}</span>
        {!item.finished_at && <span className="text-muted">{t("items.plannedEnd", { day: dayIn(item.planned_end, project.timezone, "en") })}</span>}
        <Facts item={item} />
      </p>
      {item.round > item.rounds && item.rounds > 0 && <Notice>{t("items.overRounds")}</Notice>}
      <Blockers item={item} />
      {(item.course_id ?? item.guide_id) && (
        <p>
          {item.course_id && (can("course.manage") ? <Link to={`/courses/${item.course_id}`}>{t("items.openCourse")}</Link> : t("items.hasCourse"))}
          {item.guide_id && t("items.hasGuide")}
        </p>
      )}
      <Tasks project={project} item={item} manage={manage} />
      <Builds item={item} crew={project.crew} going={going} />
      {open === "move" && <MoveDialog project={project} item={item} onClose={() => setOpen(null)} />}
      {open === "details" && <Details item={item} onClose={() => setOpen(null)} />}
    </Page>
  );
}
