import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime, day, dayIn } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useDirectory, useGroups, useStaffCourse } from "./data";
import { Picker } from "./parts";

type Row = Schemas["LearnerRow"];
type Enrolled = Schemas["EnrolledOut"];

/** Choose people and groups. For one course, or for a path of courses. */
export function AddPeople({ title, send, onDone, onClose }: {
  title: string;
  send: (body: Schemas["EnrolIn"]) => Promise<Enrolled>;
  onDone: (result: Enrolled) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const people = useDirectory();
  const groups = useGroups();
  const [users, setUsers] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const add = useChange<Enrolled>((r) => {
    onDone(r);
    onClose();
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const due_on = formValues(e.currentTarget)["due_on"] || null;
    if (!add.isPending && users.length + chosen.length > 0) add.mutate(() => send({ user_ids: users, group_ids: chosen, due_on }));
  };
  return (
    <Dialog title={title} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error ?? people.error ?? groups.error} />
        {people.isPending && <Loading />}
        <Picker label={t("enrol.groups")} options={(groups.data ?? []).map((g) => ({ id: g.id, name: g.name }))} chosen={chosen} onChange={setChosen} />
        <Picker label={t("courses.people")} options={(people.data ?? []).map((p) => ({ id: p.id, name: p.name, note: p.login_id }))} chosen={users} onChange={setUsers} />
        <TextField type="date" name="due_on" label={t("enrol.due")} hint={t("enrol.dueHint")} />
        <div>
          <Button type="submit" kind="primary" busy={add.isPending} disabled={users.length + chosen.length === 0}>
            {t("enrol.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function DueDialog({ row, onClose }: { row: Row; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const due_on = formValues(e.currentTarget)["due_on"] || null;
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/enrolments/{enrolment_id}", { params: { path: { enrolment_id: row.enrolment_id } }, body: { due_on } })));
  };
  return (
    <Dialog title={t("enrol.dueOf", { name: row.name })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField type="date" name="due_on" label={t("enrol.due")} hint={t("enrol.dueHint")} defaultValue={row.due_on ?? ""} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Flags({ row }: { row: Row }) {
  const { t, language } = useI18n();
  const change = useChange<unknown>();
  if (row.flags.length === 0) return t("studio.none");
  return (
    <ul className="grid gap-2">
      {row.flags.map((f) => (
        <li key={f.id}>
          <p>
            {named(t, "flag", f.code)} ({f.step}, {dateTime(f.at, language)})
          </p>
          <Button
            busy={change.isPending}
            aria-label={t("flag.reviewedOf", { name: row.name })}
            onClick={() => change.mutate(() => unwrap(client.POST("/api/attempt-flags/{flag_id}/review", { params: { path: { flag_id: f.id } } })))}
          >
            {t("flag.reviewed")}
          </Button>
        </li>
      ))}
      <ErrorNotice error={change.error} />
    </ul>
  );
}

export function Component() {
  const { t, language } = useI18n();
  const { courseId = "" } = useParams();
  const key = useKeys();
  const params = { path: { course_id: courseId } };
  const course = useStaffCourse(courseId);
  const live = course.data?.published;
  const { org } = useMe();
  const list = useQuery({
    queryKey: key("roster", courseId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/courses/{course_id}/people", { params, signal })),
  });
  const [adding, setAdding] = useState(false);
  const [due, setDue] = useState<Row | null>(null);
  const [note, setNote] = useState("");
  const change = useChange<unknown>();
  const behind = list.data?.filter((r) => live && r.version !== null && r.version < live.number && !r.completed_at).length ?? 0;
  const error = list.error ?? course.error;
  return (
    <Page
      title={live ? t("enrol.peopleIn", { course: live.title }) : t("courses.people")}
      actions={
        <Link to="/courses" className="btn">
          {t("courses.back")}
        </Link>
      }
    >
      {error && <ErrorNotice error={error} onRetry={() => void list.refetch()} />}
      {note && <Notice kind="done">{note}</Notice>}
      <ErrorNotice error={change.error} />
      <Panel>
        <div className="flex flex-wrap gap-3">
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("enrol.addPeople")}
          </Button>
          {behind > 0 && (
            <Button
              busy={change.isPending}
              onClick={() => {
                if (confirm(t("enrol.moveSure", { n: behind }))) {
                  change.mutate(async () => {
                    const { moved } = await unwrap(client.POST("/api/courses/{course_id}/move", { params }));
                    setNote(t("enrol.moved", { n: moved }));
                  });
                }
              }}
            >
              {t("enrol.move", { n: behind })}
            </Button>
          )}
        </div>
        {adding && (
          <AddPeople
            title={t("enrol.addPeople")}
            send={(body) => unwrap(client.POST("/api/courses/{course_id}/people", { params, body }))}
            onDone={(r) => setNote(t("enrol.added", { added: r.added, unchanged: r.unchanged }))}
            onClose={() => setAdding(false)}
          />
        )}
        {due && <DueDialog row={due} onClose={() => setDue(null)} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <p>{t("enrol.nobody")}</p>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("courses.people")}
            rows={list.data}
            rowKey={(r) => r.enrolment_id}
            columns={[
              {
                label: t("enrol.person"),
                cell: (r) => (
                  <>
                    {r.name} <bdi className="text-muted">{r.login_id}</bdi>
                  </>
                ),
              },
              {
                label: t("enrol.progress"),
                cell: (r) => (r.completed_at ? t("learn.finished", { date: dayIn(r.completed_at, org.timezone, language) }) : r.version === null ? t("step.open") : t("learn.steps", { done: r.steps_done, total: r.steps })),
              },
              { label: t("enrol.due"), cell: (r) => (r.due_on ? day(r.due_on, language) : t("studio.none")) },
              { label: t("enrol.source"), cell: (r) => named(t, "source", r.source) },
              { label: t("flag.title"), cell: (r) => <Flags row={r} /> },
              {
                label: t("enrol.actions"),
                cell: (r) =>
                  r.completed_at ? (
                    <Button
                      aria-label={t("enrol.renewOf", { name: r.name })}
                      busy={change.isPending}
                      onClick={() => {
                        if (confirm(t("enrol.renewSure", { name: r.name }))) {
                          change.mutate(() => unwrap(client.POST("/api/enrolments/{enrolment_id}/renew", { params: { path: { enrolment_id: r.enrolment_id } } })));
                        }
                      }}
                    >
                      {t("enrol.renew")}
                    </Button>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      <Button aria-label={t("enrol.dueOf", { name: r.name })} onClick={() => setDue(r)}>
                        {t("enrol.due")}
                      </Button>
                      <Button
                        aria-label={t("courses.remove", { name: r.name })}
                        busy={change.isPending}
                        onClick={() => {
                          if (confirm(t("enrol.removeSure", { name: r.name }))) {
                            change.mutate(() => unwrap(client.DELETE("/api/enrolments/{enrolment_id}", { params: { path: { enrolment_id: r.enrolment_id } } })));
                          }
                        }}
                      >
                        {t("enrol.remove")}
                      </Button>
                    </div>
                  ),
              },
            ]}
          />
        )}
      </Panel>
    </Page>
  );
}
