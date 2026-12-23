import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { useCourses, useDirectory, useGroups, usePaths } from "./data";
import { moved, Picker, RowTools, useView, Views } from "./parts";
import { AddPeople } from "./Roster";

type Group = Schemas["GroupOut"];
type Path = Schemas["PathOut"];
type Rule = Schemas["RuleOut"];

function GroupDialog({ group, onClose }: { group: Group | null; onClose: () => void }) {
  const { t } = useI18n();
  const people = useDirectory();
  const [members, setMembers] = useState(group?.member_ids ?? []);
  const [teachers, setTeachers] = useState(group?.teacher_ids ?? []);
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = { name: formValues(e.currentTarget)["name"] ?? "", member_ids: members, teacher_ids: teachers, row_version: group?.row_version ?? 0 };
    if (save.isPending) return;
    save.mutate(() => unwrap(group ? client.PUT("/api/groups/{group_id}", { params: { path: { group_id: group.id } }, body }) : client.POST("/api/groups", { body })));
  };
  const all = people.data ?? [];
  const option = (p: Schemas["PersonOut"]) => ({ id: p.id, name: p.name, note: p.login_id });
  return (
    <Dialog title={t(group ? "groups.change" : "groups.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error ?? people.error} />
        <TextField name="name" required maxLength={120} label={t("courses.name")} defaultValue={group?.name} />
        {people.isPending && <Loading />}
        <Picker label={t("groups.members")} options={all.map(option)} chosen={members} onChange={setMembers} />
        <Picker label={t("groups.teachers")} options={all.filter((p) => p.teaches).map(option)} chosen={teachers} onChange={setTeachers} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Groups() {
  const { t } = useI18n();
  const list = useGroups();
  const [open, setOpen] = useState<Group | "new" | null>(null);
  const remove = useChange<unknown>();
  return (
    <Panel title={t("enrol.groups")}>
      <p className="max-w-prose">{t("groups.help")}</p>
      <div>
        <Button kind="primary" onClick={() => setOpen("new")}>
          {t("groups.new")}
        </Button>
      </div>
      {open && <GroupDialog group={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <ErrorNotice error={remove.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("groups.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((g) => (
          <li key={g.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
            <div>
              <h3>{g.name}</h3>
              <p className="text-muted">{t("groups.counts", { members: g.member_ids.length, teachers: g.teacher_ids.length })}</p>
            </div>
            <div className="flex gap-2">
              <Button aria-label={t("enrol.changeOf", { name: g.name })} onClick={() => setOpen(g)}>
                {t("enrol.change")}
              </Button>
              <Button
                aria-label={t("courses.remove", { name: g.name })}
                busy={remove.isPending}
                onClick={() => {
                  if (confirm(t("groups.removeSure", { name: g.name }))) remove.mutate(() => unwrap(client.DELETE("/api/groups/{group_id}", { params: { path: { group_id: g.id } } })));
                }}
              >
                {t("enrol.remove")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function PathDialog({ path, onClose }: { path: Path | null; onClose: () => void }) {
  const { t } = useI18n();
  const courses = useCourses();
  const [chosen, setChosen] = useState(path?.course_ids ?? []);
  const save = useChange<unknown>(onClose);
  const titles = new Map(courses.data?.map((c) => [c.id, c.title]));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { code: v["code"] ?? "", title: v["title"] ?? "", course_ids: chosen, row_version: path?.row_version ?? 0 };
    if (save.isPending) return;
    save.mutate(() => unwrap(path ? client.PUT("/api/paths/{path_id}", { params: { path: { path_id: path.id } }, body }) : client.POST("/api/paths", { body })));
  };
  return (
    <Dialog title={t(path ? "paths.change" : "paths.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error ?? courses.error} />
        <TextField name="title" required maxLength={200} label={t("courses.name")} defaultValue={path?.title} />
        <TextField name="code" required maxLength={64} dir="ltr" label={t("courses.code")} hint={t("courses.codeHint")} defaultValue={path?.code} />
        {chosen.length > 0 && (
          <div>
            <p className="font-semibold">{t("paths.order")}</p>
            <ol className="ms-6 list-decimal">
              {chosen.map((id, i) => {
                const name = titles.get(id) ?? id;
                return (
                  <li key={id} className="py-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      {name}
                      <RowTools name={name} first={i === 0} last={i === chosen.length - 1} onMove={(by) => setChosen(moved(chosen, i, by))} onRemove={() => setChosen(chosen.filter((x) => x !== id))} />
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        )}
        <Picker label={t("nav.courses")} options={(courses.data ?? []).filter((c) => !c.archived).map((c) => ({ id: c.id, name: c.title, note: c.code }))} chosen={chosen} onChange={setChosen} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending} disabled={chosen.length === 0}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Paths() {
  const { t } = useI18n();
  const list = usePaths();
  const courses = useCourses();
  const titles = new Map(courses.data?.map((c) => [c.id, c.title]));
  const [open, setOpen] = useState<Path | "new" | null>(null);
  const [adding, setAdding] = useState<Path | null>(null);
  const [note, setNote] = useState("");
  return (
    <Panel title={t("enrol.paths")}>
      <p className="max-w-prose">{t("paths.help")}</p>
      <div>
        <Button kind="primary" onClick={() => setOpen("new")}>
          {t("paths.new")}
        </Button>
      </div>
      {note && <Notice kind="done">{note}</Notice>}
      {open && <PathDialog path={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      {adding && (
        <AddPeople
          title={t("enrol.addTo", { name: adding.title })}
          send={(body) => unwrap(client.POST("/api/paths/{path_id}/people", { params: { path: { path_id: adding.id } }, body }))}
          onDone={(r) => setNote(t("enrol.added", { added: r.added, unchanged: r.unchanged }))}
          onClose={() => setAdding(null)}
        />
      )}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("paths.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((p) => (
          <li key={p.id} className="grid gap-2 py-3">
            <h3>
              {p.title} <bdi className="font-normal text-muted">{p.code}</bdi>
            </h3>
            <ol className="ms-6 list-decimal">
              {p.course_ids.map((id) => (
                <li key={id}>{titles.get(id) ?? id}</li>
              ))}
            </ol>
            <p className="text-muted">{t("paths.members", { n: p.members })}</p>
            <div className="flex flex-wrap gap-2">
              <Button aria-label={t("enrol.addTo", { name: p.title })} onClick={() => setAdding(p)}>
                {t("enrol.addPeople")}
              </Button>
              <Button aria-label={t("enrol.changeOf", { name: p.title })} onClick={() => setOpen(p)}>
                {t("enrol.change")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

const lines = (text: string | undefined) => (text ?? "").split("\n").map((x) => x.trim()).filter(Boolean);

function RuleDialog({ rule, onClose }: { rule: Rule | null; onClose: () => void }) {
  const { t } = useI18n();
  const courses = useCourses();
  const paths = usePaths();
  const save = useChange<unknown>(onClose);
  const match = useMutation({ mutationFn: (body: Schemas["RuleIn"]) => unwrap(client.POST("/api/enrolment-rules/match", { body })) });
  const [active, setActive] = useState(rule?.active ?? true);
  const bodyOf = (form: HTMLFormElement): Schemas["RuleIn"] => {
    const v = formValues(form);
    const [what, id = ""] = (v["target"] ?? "").split(" ");
    return {
      name: v["name"] ?? "",
      active,
      course_id: what === "course" ? id : null,
      path_id: what === "path" ? id : null,
      work_roles: lines(v["work_roles"]),
      departments: lines(v["departments"]),
      locations: lines(v["locations"]),
      hired_from: v["hired_from"] || null,
      due_days: v["due_days"] ? Number(v["due_days"]) : null,
      row_version: rule?.row_version ?? 0,
    };
  };
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = bodyOf(e.currentTarget);
    if (save.isPending) return;
    save.mutate(() => unwrap(rule ? client.PUT("/api/enrolment-rules/{rule_id}", { params: { path: { rule_id: rule.id } }, body }) : client.POST("/api/enrolment-rules", { body })));
  };
  const ready = courses.data && paths.data;
  return (
    <Dialog title={t(rule ? "rules.change" : "rules.new")} onClose={onClose}>
      <ErrorNotice error={courses.error ?? paths.error} />
      {!ready ? (
        <Loading />
      ) : (
        <form className="grid gap-4" onSubmit={submit} onChange={() => match.reset()}>
          <TextField name="name" required maxLength={120} label={t("courses.name")} defaultValue={rule?.name} />
          <SelectField name="target" required label={t("rules.target")} defaultValue={rule ? (rule.course_id ? `course ${rule.course_id}` : `path ${rule.path_id ?? ""}`) : ""}>
            <option value="">{t("courses.choose")}</option>
            <optgroup label={t("nav.courses")}>
              {courses.data
                .filter((c) => c.published && !c.archived)
                .map((c) => (
                  <option key={c.id} value={`course ${c.id}`}>
                    {c.title}
                  </option>
                ))}
            </optgroup>
            <optgroup label={t("enrol.paths")}>
              {paths.data.map((p) => (
                <option key={p.id} value={`path ${p.id}`}>
                  {p.title}
                </option>
              ))}
            </optgroup>
          </SelectField>
          <p>{t("rules.empty")}</p>
          <TextArea name="work_roles" label={t("rules.roles")} hint={t("courses.perLine")} defaultValue={rule?.work_roles.join("\n")} />
          <TextArea name="departments" label={t("rules.departments")} hint={t("courses.perLine")} defaultValue={rule?.departments.join("\n")} />
          <TextArea name="locations" label={t("rules.locations")} hint={t("courses.perLine")} defaultValue={rule?.locations.join("\n")} />
          <TextField name="hired_from" type="date" label={t("rules.hired")} defaultValue={rule?.hired_from ?? ""} />
          <TextField name="due_days" type="number" min={1} max={730} label={t("rules.due")} defaultValue={rule?.due_days ?? ""} />
          <Check label={t("rules.active")} checked={active} onChange={(e) => setActive(e.target.checked)} />
          <ErrorNotice error={save.error ?? match.error} />
          {match.data && (
            <Notice>
              <p>{t("rules.matches", { n: match.data.people })}</p>
              <p>{match.data.names.join(", ")}</p>
            </Notice>
          )}
          <div className="flex flex-wrap gap-3">
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("app.save")}
            </Button>
            <Button
              busy={match.isPending}
              onClick={(e) => {
                const { form } = e.currentTarget;
                if (form?.reportValidity()) match.mutate(bodyOf(form));
              }}
            >
              {t("rules.try")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function Rules() {
  const { t, language } = useI18n();
  const key = useKeys();
  const list = useQuery({ queryKey: key("rules"), queryFn: ({ signal }) => unwrap(client.GET("/api/enrolment-rules", { signal })) });
  const courses = useCourses();
  const paths = usePaths();
  const [open, setOpen] = useState<Rule | "new" | null>(null);
  const remove = useChange<unknown>();
  const target = (r: Rule) => courses.data?.find((c) => c.id === r.course_id)?.title ?? paths.data?.find((p) => p.id === r.path_id)?.title ?? "";
  return (
    <Panel title={t("enrol.rules")}>
      <p className="max-w-prose">{t("rules.help")}</p>
      <div>
        <Button kind="primary" onClick={() => setOpen("new")}>
          {t("rules.new")}
        </Button>
      </div>
      {open && <RuleDialog rule={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <ErrorNotice error={remove.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("rules.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((r) => (
          <li key={r.id} className="grid gap-2 py-3">
            <div className="flex flex-wrap items-center gap-3">
              <h3>{r.name}</h3>
              <Tag kind={r.active ? "good" : "plain"}>{t(r.active ? "rules.on" : "rules.off")}</Tag>
            </div>
            <dl className="grid gap-x-6 sm:grid-cols-[12rem_1fr]">
              {[
                [t("rules.target"), target(r)],
                [t("rules.roles"), r.work_roles.join(", ")],
                [t("rules.departments"), r.departments.join(", ")],
                [t("rules.locations"), r.locations.join(", ")],
                [t("rules.hired"), r.hired_from ? day(r.hired_from, language) : ""],
                [t("rules.due"), r.due_days ? String(r.due_days) : ""],
              ]
                .filter(([, value]) => value)
                .map(([label, value]) => (
                  <div key={label} className="contents">
                    <dt className="text-muted">{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
            </dl>
            <div className="flex flex-wrap gap-2">
              <Button aria-label={t("enrol.changeOf", { name: r.name })} onClick={() => setOpen(r)}>
                {t("enrol.change")}
              </Button>
              <Button
                aria-label={t("courses.remove", { name: r.name })}
                busy={remove.isPending}
                onClick={() => {
                  if (confirm(t("rules.removeSure", { name: r.name }))) remove.mutate(() => unwrap(client.DELETE("/api/enrolment-rules/{rule_id}", { params: { path: { rule_id: r.id } } })));
                }}
              >
                {t("enrol.remove")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function Import() {
  const { t } = useI18n();
  const [csv, setCsv] = useState("");
  const [file, setFile] = useState(0);
  const send = useChange<Schemas["ImportOut"]>((r) => {
    if (!r.applied) return;
    setCsv("");
    setFile((n) => n + 1);
  });
  const go = (dry_run: boolean) => send.mutate(() => unwrap(client.POST("/api/enrolments/import", { body: { csv, dry_run } })));
  const result = send.data;
  return (
    <Panel title={t("enrol.import")}>
      <p className="max-w-prose">{t("import.help")}</p>
      <pre dir="ltr" className="rounded-md border border-line bg-paper p-3 whitespace-pre-wrap wrap-anywhere">
        {"login,course,due\nw.asha,DL-START,2027-01-31"}
      </pre>
      <TextField
        key={file}
        type="file"
        accept=".csv,text/csv"
        label={t("studio.file")}
        onChange={(e) => {
          send.reset();
          setCsv("");
          void e.target.files?.[0]?.text().then(setCsv);
        }}
      />
      <ErrorNotice error={send.error} />
      {result && (
        <Notice kind={result.problems.length > 0 ? "error" : result.applied ? "done" : "info"}>
          <p>{t(result.applied ? "import.done" : "import.would", { rows: result.rows, added: result.added, unchanged: result.unchanged })}</p>
          {result.problems.length > 0 && (
            <>
              <p>{t("import.problems", { n: result.problems.length })}</p>
              <ul>
                {result.problems.slice(0, 50).map((p, i) => (
                  <li key={i}>
                    {t("import.row", { row: p.row, problem: named(t, "import", p.code) })} <bdi>{p.value}</bdi>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Notice>
      )}
      <div className="flex flex-wrap gap-3">
        <Button kind={result ? "plain" : "primary"} disabled={!csv} busy={send.isPending} onClick={() => go(true)}>
          {t("import.check")}
        </Button>
        {result && !result.applied && result.problems.length === 0 && (
          <Button kind="primary" disabled={!csv} busy={send.isPending} onClick={() => go(false)}>
            {t("import.apply")}
          </Button>
        )}
      </div>
    </Panel>
  );
}

const VIEWS: readonly (readonly [string, Key])[] = [
  ["groups", "enrol.groups"],
  ["paths", "enrol.paths"],
  ["rules", "enrol.rules"],
  ["import", "enrol.import"],
];

export function Component() {
  const { t } = useI18n();
  const view = useView(["groups", "paths", "rules", "import"]);
  return (
    <Page title={t("nav.enrolment")}>
      <Views label={t("enrol.views")} views={VIEWS} now={view} />
      {view === "groups" && <Groups />}
      {view === "paths" && <Paths />}
      {view === "rules" && <Rules />}
      {view === "import" && <Import />}
    </Page>
  );
}
