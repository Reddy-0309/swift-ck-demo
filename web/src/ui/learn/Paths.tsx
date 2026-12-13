import { useState } from "react";
import { api } from "../../lib/api";
import { minutesLabel, swapped, type CourseRow, type Group, type PathRow, type Person } from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../icons";
import { Button, Empty, ErrorNotice, Field, Modal, Notice, Panel, Pill, useToast } from "../kit";

function PathDialog({ path, courses, onClose, onSaved }: { path?: PathRow; courses: CourseRow[]; onClose: () => void; onSaved: (p: PathRow) => void }) {
  const [title, setTitle] = useState(path?.title ?? "");
  const [summary, setSummary] = useState(path?.summary ?? "");
  const [sequential, setSequential] = useState(path?.sequential ?? true);
  const [ids, setIds] = useState<string[]>(path?.courses.map((c) => c.id) ?? []);
  const action = useAction<PathRow>();
  const byId = new Map(courses.map((c) => [c.id, c]));
  const free = courses.filter((c) => c.status !== "archived" && !ids.includes(c.id));
  const save = () =>
    void action.run(
      () =>
        path
          ? api.patch<PathRow>(`/lms/paths/${path.id}`, { title: title.trim(), summary, sequential, course_ids: ids })
          : api.post<PathRow>("/lms/paths", { title: title.trim(), summary, sequential, course_ids: ids }),
      onSaved,
    );
  return (
    <Modal
      open
      title={path ? "Edit learning path" : "New learning path"}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button busy={action.busy} disabled={title.trim().length < 2 || ids.length === 0} onClick={save}>
            {path ? "Save changes" : "Create path"}
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Path name" hint="For example “New joiner path”.">
          <input value={title} onChange={(e) => setTitle(e.target.value)} autoFocus />
        </Field>
        <Field label="Summary (optional)">
          <textarea rows={2} value={summary} onChange={(e) => setSummary(e.target.value)} />
        </Field>
        <label className="check">
          <input type="checkbox" checked={sequential} onChange={(e) => setSequential(e.target.checked)} />
          Learners take the courses in this order. Each opens when the one before is finished.
        </label>
        <div>
          <strong className="small">Courses in this path</strong>
          {ids.length === 0 ? (
            <p className="muted small">Add at least one course from the list below.</p>
          ) : (
            <ol className="lx-reorder">
              {ids.map((id, i) => (
                <li key={id}>
                  <span className="lx-mark todo" aria-hidden>
                    {i + 1}
                  </span>
                  <span>{byId.get(id)?.title ?? "Course"}</span>
                  <button type="button" className="icon-btn" aria-label={`Move ${byId.get(id)?.title} up`} disabled={i === 0} onClick={() => setIds(swapped(ids, i, i - 1))}>
                    <Icon name="chevronDown" size={16} className="flip" />
                  </button>
                  <button type="button" className="icon-btn" aria-label={`Move ${byId.get(id)?.title} down`} disabled={i === ids.length - 1} onClick={() => setIds(swapped(ids, i, i + 1))}>
                    <Icon name="chevronDown" size={16} />
                  </button>
                  <button type="button" className="icon-btn" aria-label={`Remove ${byId.get(id)?.title} from the path`} onClick={() => setIds(ids.filter((x) => x !== id))}>
                    <Icon name="trash" size={16} />
                  </button>
                </li>
              ))}
            </ol>
          )}
          {free.length > 0 && (
            <Field label="Add a course">
              <select value="" onChange={(e) => e.target.value && setIds([...ids, e.target.value])}>
                <option value="">Choose a course…</option>
                {free.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                    {c.status !== "published" ? " (draft)" : ""}
                  </option>
                ))}
              </select>
            </Field>
          )}
        </div>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function Assign({ path, onChanged }: { path: PathRow; onChanged: (p: PathRow) => void }) {
  const groups = useQuery(() => api.get<Group[]>("/lms/groups"), []);
  const people = useQuery(() => api.get<Person[]>("/lms/people"), []);
  const roles = [...new Set((people.data ?? []).map((p) => p.work_role).filter((r): r is string => !!r))].sort();
  const [audience, setAudience] = useState<"all" | "role" | "group">("group");
  const [value, setValue] = useState("");
  const [days, setDays] = useState<number | "">(30);
  const add = useAction<PathRow & { enrolled: number }>();
  const del = useAction<PathRow>();
  const toast = useToast();
  const draftCourses = path.courses.filter((c) => c.status !== "published").length;

  return (
    <div className="stack">
      {draftCourses > 0 && <Notice tone="warn">{draftCourses === 1 ? "One course in this path is not live yet" : `${draftCourses} courses in this path are not live yet`}. Learners see a course only once it is published.</Notice>}
      {path.rules.length > 0 && (
        <ul className="plain-list">
          {path.rules.map((r) => (
            <li key={`${r.audience}:${r.value ?? ""}`} className="lx-rule">
              <span>
                <strong>{r.audience === "all" ? "Everyone" : (r.label ?? r.value ?? "").replace(/_/g, " ")}</strong>
                <span className="muted small">
                  {r.audience === "group" && " · group"} · {r.due_days ? `each course due ${r.due_days} days after enrolment` : "no due date"}
                </span>
              </span>
              <Button
                variant="ghost"
                size="sm"
                busy={del.busy}
                onClick={() => void del.run(() => api.del<PathRow>(`/lms/paths/${path.id}/assignments?audience=${r.audience}${r.value ? `&value=${encodeURIComponent(r.value)}` : ""}`), onChanged)}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="lx-rule-form">
        <Field label="Assign to">
          <select
            value={audience}
            onChange={(e) => {
              setAudience(e.target.value as "all" | "role" | "group");
              setValue("");
            }}
          >
            <option value="group">A group</option>
            <option value="role">One job</option>
            <option value="all">Everyone</option>
          </select>
        </Field>
        {audience === "group" && (
          <Field label="Group">
            <select value={value} onChange={(e) => setValue(e.target.value)}>
              <option value="">Choose a group</option>
              {groups.data?.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.members})
                </option>
              ))}
            </select>
          </Field>
        )}
        {audience === "role" && (
          <Field label="Job">
            <select value={value} onChange={(e) => setValue(e.target.value)}>
              <option value="">Choose a job</option>
              {roles.map((r) => (
                <option key={r} value={r}>
                  {r.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Due after (days)">
          <input type="number" min={1} max={730} value={days} onChange={(e) => setDays(e.target.value ? Number(e.target.value) : "")} />
        </Field>
        <Button
          busy={add.busy}
          disabled={audience !== "all" && !value}
          onClick={() =>
            void add.run(
              () => api.post<PathRow & { enrolled: number }>(`/lms/paths/${path.id}/assignments`, { audience, value: audience === "all" ? null : value, due_days: days || null }),
              (r) => {
                toast(`${r.enrolled} ${r.enrolled === 1 ? "enrolment" : "enrolments"} made`);
                onChanged(r);
              },
            )
          }
        >
          Assign path
        </Button>
      </div>
      <ErrorNotice error={add.error ?? del.error} />
    </div>
  );
}

/** Learning paths: a named sequence of courses, assigned together. */
export function PathsTab() {
  const paths = useQuery(() => api.get<PathRow[]>("/lms/paths"), []);
  const courses = useQuery(() => api.get<CourseRow[]>("/lms/courses"), []);
  const [editing, setEditing] = useState<PathRow | "new" | null>(null);
  const [removing, setRemoving] = useState<PathRow | null>(null);
  const del = useAction();
  const rows = paths.data ?? [];
  const patch = (p: PathRow) => paths.setData((prev) => (prev ?? []).map((x) => (x.id === p.id ? p : x)));

  return (
    <div className="stack">
      <ErrorNotice error={paths.error ?? courses.error} />
      <div className="row" style={{ justifyContent: "space-between" }}>
        <p className="muted" style={{ margin: 0 }}>
          A path is a set of courses taken in order, such as a new-joiner programme. Assign it once and each person is enrolled in every course.
        </p>
        <Button icon="plus" onClick={() => setEditing("new")}>
          New path
        </Button>
      </div>
      {paths.data && rows.length === 0 && (
        <Empty title="No learning paths yet" action={<Button onClick={() => setEditing("new")}>Create the first path</Button>}>
          Chain courses together, and make later ones wait for earlier ones.
        </Empty>
      )}
      {rows.map((p) => (
        <Panel
          key={p.id}
          title={
            <>
              {p.title} {p.sequential && <Pill tone="blue">In order</Pill>}
            </>
          }
          actions={
            <span className="row" style={{ gap: 4 }}>
              <Button variant="ghost" size="sm" onClick={() => setEditing(p)}>
                Edit
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setRemoving(p)}>
                Delete
              </Button>
            </span>
          }
        >
          {p.summary && <p className="muted" style={{ marginTop: 0 }}>{p.summary}</p>}
          <ol className="lx-reorder">
            {p.courses.map((c, i) => (
              <li key={c.id}>
                <span className="lx-mark todo" aria-hidden>
                  {i + 1}
                </span>
                <span>
                  {c.title} <span className="muted small">· {minutesLabel(c.minutes)}</span>
                </span>
                {c.status !== "published" && <Pill tone="gray">Draft</Pill>}
              </li>
            ))}
          </ol>
          <Assign path={p} onChanged={patch} />
        </Panel>
      ))}
      {editing && courses.data && (
        <PathDialog
          path={editing === "new" ? undefined : editing}
          courses={courses.data}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void paths.reload();
          }}
        />
      )}
      {removing && (
        <Modal
          open
          title="Delete this path?"
          onClose={() => setRemoving(null)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setRemoving(null)}>
                Keep it
              </Button>
              <Button
                variant="danger"
                busy={del.busy}
                onClick={() =>
                  void del.run(() => api.del(`/lms/paths/${removing.id}`), () => {
                    setRemoving(null);
                    void paths.reload();
                  })
                }
              >
                Delete path
              </Button>
            </>
          }
        >
          <p>“{removing.title}” and its assignment rules will be removed. Courses and anyone’s progress stay as they are.</p>
          <ErrorNotice error={del.error} />
        </Modal>
      )}
    </div>
  );
}
