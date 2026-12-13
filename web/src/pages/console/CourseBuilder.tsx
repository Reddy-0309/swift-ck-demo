import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../lib/api";
import {
  KIND_LABEL,
  minutesLabel,
  sizeLabel,
  stepLabel,
  swapped,
  type AssignmentRule,
  type Course,
  type EditableKind,
  type Group,
  type Person,
  type Step,
  type StepKind,
} from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon, type IconName } from "../../ui/icons";
import { Button, ErrorNotice, Field, Modal, Notice, PageHeader, Panel, Pill, Tabs, useToast } from "../../ui/kit";
import { PackageDialog, StepDialog, VideoDialog } from "../../ui/learn/editors";
import { CourseResults } from "../../ui/learn/Reports";

type Tab = "content" | "people" | "results" | "settings";
type CourseDetail = Course & { assignments: AssignmentRule[] };

const KIND_ICON: Record<StepKind, IconName> = { lesson: "book", quiz: "checklist", link: "globe", video: "play", package: "layers" };

export default function CourseBuilder() {
  const { courseId = "" } = useParams();
  const course = useQuery(() => api.get<CourseDetail>(`/lms/courses/${courseId}`), [courseId]);
  const [tab, setTab] = useState<Tab>("content");
  const toast = useToast();
  const c = course.data;
  const publish = useAction<Course>();

  // Replace the course with what the server returns after an edit; keep the rules it already has.
  const apply = (next: Course) => course.setData((prev) => (prev ? { ...prev, ...next, assignments: prev.assignments } : prev) as CourseDetail);

  return (
    <div className="page">
      <PageHeader
        crumbs={<Link to="/learning">Learning</Link>}
        title={
          <>
            {c?.title ?? "Course"} {c && <Pill tone={c.status === "published" ? "green" : "gray"}>{c.status === "published" ? "Live" : c.status === "draft" ? "Draft" : "Archived"}</Pill>}
          </>
        }
        subtitle={c ? `${c.items.length} ${c.items.length === 1 ? "step" : "steps"} · ${minutesLabel(c.items.reduce((n, i) => n + i.minutes, 0))}` : undefined}
        actions={
          c && (
            <>
              <Link className="btn btn-secondary" to={`/learning/${c.id}/preview`}>
                <Icon name="play" size={16} />
                Preview as learner
              </Link>
              {c.status === "published" ? (
                <Button variant="secondary" busy={publish.busy} onClick={() => void publish.run(() => api.post<Course>(`/lms/courses/${c.id}/unpublish`), (x) => { apply(x); toast("Course taken offline"); })}>
                  Take offline
                </Button>
              ) : (
                <Button busy={publish.busy} disabled={c.status === "archived"} onClick={() => void publish.run(() => api.post<Course>(`/lms/courses/${c.id}/publish`), (x) => { apply(x); toast("Course is live"); void course.reload(); })}>
                  Publish
                </Button>
              )}
            </>
          )
        }
      />
      <ErrorNotice error={course.error ?? publish.error} />
      {c && (
        <>
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "content", label: "Content", count: c.items.length },
              { id: "people", label: "Assign" },
              { id: "results", label: "Results" },
              { id: "settings", label: "Settings" },
            ]}
          />
          {c.status === "draft" && tab !== "content" && tab !== "settings" && <Notice>This course is a draft. Publish it so learners can see it and assignments take effect.</Notice>}
          {tab === "content" && <ContentTab course={c} onChange={apply} />}
          {tab === "people" && <PeopleTab course={c} reload={course.reload} />}
          {tab === "results" && <CourseResults courseId={c.id} />}
          {tab === "settings" && <SettingsTab course={c} onChange={apply} />}
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- content

function ContentTab({ course, onChange }: { course: Course; onChange: (c: Course) => void }) {
  const [editing, setEditing] = useState<{ kind: EditableKind; step?: Step } | null>(null);
  const [uploading, setUploading] = useState<"package" | "video" | null>(null);
  const toast = useToast();
  const [removing, setRemoving] = useState<Step | null>(null);
  const action = useAction<Course>();
  const locked = course.status === "archived";

  const move = (i: number, d: -1 | 1) => {
    const ids = swapped(course.items.map((s) => s.id), i, i + d);
    void action.run(() => api.put<Course>(`/lms/courses/${course.id}/order`, { item_ids: ids }), onChange);
  };

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={action.error} />
      <Panel
        title="Steps"
        actions={
          !locked && (
            <div className="row wrap" style={{ gap: 6 }}>
              <Button variant="secondary" size="sm" icon="book" onClick={() => setEditing({ kind: "lesson" })}>
                Lesson
              </Button>
              <Button variant="secondary" size="sm" icon="checklist" onClick={() => setEditing({ kind: "quiz" })}>
                Quiz
              </Button>
              <Button variant="secondary" size="sm" icon="globe" onClick={() => setEditing({ kind: "link" })}>
                Link
              </Button>
              <Button variant="secondary" size="sm" icon="play" onClick={() => setUploading("video")}>
                Upload video
              </Button>
              <Button size="sm" icon="upload" onClick={() => setUploading("package")}>
                Upload package
              </Button>
            </div>
          )
        }
        flush
      >
        {course.items.length === 0 ? (
          <div className="empty">
            <strong>No steps yet</strong>
            <span>Add a lesson or quiz, or upload a SCORM, xAPI or cmi5 package from your authoring tool.</span>
          </div>
        ) : (
          <ol className="lx-editlist">
            {course.items.map((s, i) => (
              <li key={s.id}>
                <span className="lx-mark todo" aria-hidden>
                  {i + 1}
                </span>
                <span className="lx-editlist-main">
                  <strong>{s.title}</strong>
                  <span className="muted small">
                    <Icon name={KIND_ICON[s.kind]} size={13} /> {stepLabel(s)} · {minutesLabel(s.minutes)}
                    {s.package && ` · ${sizeLabel(s.package.size_bytes)}`}
                    {!s.required && " · Optional"}
                    {s.task_ids.length > 0 && ` · ${s.task_ids.length} linked ${s.task_ids.length === 1 ? "guide" : "guides"}`}
                  </span>
                </span>
                {!locked && (
                  <span className="row" style={{ gap: 2 }}>
                    <button type="button" className="icon-btn" aria-label={`Move ${s.title} up`} disabled={i === 0 || action.busy} onClick={() => move(i, -1)}>
                      <Icon name="chevronDown" size={16} className="flip" />
                    </button>
                    <button type="button" className="icon-btn" aria-label={`Move ${s.title} down`} disabled={i === course.items.length - 1 || action.busy} onClick={() => move(i, 1)}>
                      <Icon name="chevronDown" size={16} />
                    </button>
                    {s.kind === "package" || s.kind === "video" ? (
                      <span className="icon-btn-spacer" aria-hidden />
                    ) : (
                      <button type="button" className="icon-btn" aria-label={`Edit ${s.title}`} onClick={() => setEditing({ kind: s.kind as EditableKind, step: s })}>
                        <Icon name="edit" size={16} />
                      </button>
                    )}
                    <button type="button" className="icon-btn" aria-label={`Remove ${s.title}`} onClick={() => setRemoving(s)}>
                      <Icon name="trash" size={16} />
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ol>
        )}
      </Panel>
      <p className="muted small">
        {KIND_LABEL.package}s keep their own content and report results here. A package with several lessons is split into one step for each.
      </p>
      {editing && <StepDialog course={course} kind={editing.kind} step={editing.step} onClose={() => setEditing(null)} onSaved={onChange} />}
      {uploading === "package" && (
        <PackageDialog
          course={course}
          onClose={() => setUploading(null)}
          onSaved={(c, added) => {
            onChange(c);
            toast(added > 1 ? `Added ${added} steps from the package` : "Package added");
          }}
        />
      )}
      {uploading === "video" && (
        <VideoDialog
          course={course}
          onClose={() => setUploading(null)}
          onSaved={(c) => {
            onChange(c);
            toast("Video added");
          }}
        />
      )}
      {removing && (
        <Modal
          open
          title="Remove this step?"
          onClose={() => setRemoving(null)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setRemoving(null)}>
                Keep it
              </Button>
              <Button
                variant="danger"
                busy={action.busy}
                onClick={() => void action.run(() => api.del<Course>(`/lms/items/${removing.id}`), (c) => { onChange(c); setRemoving(null); })}
              >
                Remove step
              </Button>
            </>
          }
        >
          <p>
            “{removing.title}” and anything learners have done in it will be removed. Progress is recalculated for everyone enrolled.
          </p>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- people

function PeopleTab({ course, reload }: { course: CourseDetail; reload: () => Promise<void> }) {
  const people = useQuery(() => api.get<Person[]>("/lms/people"), []);
  const groups = useQuery(() => api.get<Group[]>("/lms/groups"), []);
  const roles = [...new Set((people.data ?? []).map((p) => p.work_role).filter((r): r is string => !!r))].sort();
  const [audience, setAudience] = useState<"all" | "role" | "group">("all");
  const [role, setRole] = useState("");
  const [group, setGroup] = useState("");
  const [days, setDays] = useState<number | "">(30);
  const [picked, setPicked] = useState<string[]>([]);
  const rule = useAction<{ enrolled: number }>();
  const enrol = useAction<{ enrolled: number }>();
  const toast = useToast();
  const live = course.status === "published";

  return (
    <div className="stack" style={{ gap: 16 }}>
      <Panel title="Standing rules">
        <p className="muted" style={{ marginTop: 0 }}>
          A rule enrols everyone it covers now and anyone who joins later, with a due date counted from when they are enrolled.
        </p>
        {(course.assignments ?? []).length > 0 && (
          <ul className="plain-list" style={{ marginBottom: 12 }}>
            {course.assignments.map((a) => (
              <li key={a.id} className="lx-rule">
                <span>
                  <strong>{a.audience === "all" ? "Everyone" : a.audience === "group" ? (a.label ?? "A group") : (a.value ?? "").replace(/_/g, " ")}</strong>
                  <span className="muted small">
                    {a.audience === "group" && " · group"}
                    {a.path_id && " · from a learning path"} · {a.due_days ? `due ${a.due_days} days after enrolment` : "no due date"}
                  </span>
                </span>
                <Button variant="ghost" size="sm" onClick={() => void api.del(`/lms/assignments/${a.id}`).then(reload)}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
        <div className="lx-rule-form">
          <Field label="Who">
            <select value={audience} onChange={(e) => setAudience(e.target.value as "all" | "role" | "group")}>
              <option value="all">Everyone</option>
              <option value="role">One job</option>
              <option value="group">A group</option>
            </select>
          </Field>
          {audience === "group" && (
            <Field label="Group" hint={groups.data && groups.data.length === 0 ? "No groups yet. Make one in Learning, Groups." : undefined}>
              <select value={group} onChange={(e) => setGroup(e.target.value)}>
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
              <select value={role} onChange={(e) => setRole(e.target.value)}>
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
            busy={rule.busy}
            disabled={(audience === "role" && !role) || (audience === "group" && !group)}
            onClick={() =>
              void rule.run(
                () => api.post<{ enrolled: number }>(`/lms/courses/${course.id}/assignments`, { audience, value: audience === "role" ? role : audience === "group" ? group : null, due_days: days || null }),
                (r) => {
                  toast(live ? `${r.enrolled} ${r.enrolled === 1 ? "person" : "people"} enrolled` : "Rule saved. It starts when you publish.");
                  void reload();
                },
              )
            }
          >
            Add rule
          </Button>
        </div>
        <ErrorNotice error={rule.error} />
      </Panel>

      <Panel title="Enrol specific people">
        {people.data && people.data.length === 0 ? (
          <p className="muted">No learners in this organisation yet. Add people from People.</p>
        ) : (
          <div className="stack">
            <div className="lx-checks cols">
              {people.data?.map((p) => (
                <label key={p.id}>
                  <input type="checkbox" checked={picked.includes(p.id)} onChange={() => setPicked(picked.includes(p.id) ? picked.filter((x) => x !== p.id) : [...picked, p.id])} />
                  {p.name.replace(/\s*\(.*\)/, "")}
                  {p.work_role && <span className="muted small"> · {p.work_role.replace(/_/g, " ")}</span>}
                </label>
              ))}
            </div>
            <ErrorNotice error={enrol.error} />
            <div>
              <Button
                busy={enrol.busy}
                disabled={!live || picked.length === 0}
                title={live ? undefined : "Publish the course first"}
                onClick={() =>
                  void enrol.run(
                    () => api.post<{ enrolled: number }>(`/lms/courses/${course.id}/enrol`, { user_ids: picked, due_days: days || null }),
                    (r) => {
                      toast(`${r.enrolled} enrolled`);
                      setPicked([]);
                    },
                  )
                }
              >
                Enrol {picked.length || ""} selected
              </Button>
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------- settings

function SettingsTab({ course, onChange }: { course: Course; onChange: (c: Course) => void }) {
  const [title, setTitle] = useState(course.title);
  const [summary, setSummary] = useState(course.summary);
  const [category, setCategory] = useState(course.category);
  const [passMark, setPassMark] = useState(course.pass_mark);
  const [certificate, setCertificate] = useState(course.certificate);
  const [sequential, setSequential] = useState(course.sequential);
  const [selfEnrol, setSelfEnrol] = useState(course.self_enrol);
  const [validMonths, setValidMonths] = useState<number | "">(course.valid_months ?? "");
  const [prereqs, setPrereqs] = useState<string[]>(course.prerequisite_ids ?? []);
  const all = useQuery(() => api.get<{ id: string; title: string; status: string }[]>("/lms/courses"), []);
  const save = useAction<Course>();
  const other = useAction<Course>();
  const navigate = useNavigate();
  const toast = useToast();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const del = useAction();

  return (
    <div className="stack" style={{ gap: 16 }}>
      <Panel title="Course details">
        <div className="stack">
          <Field label="Title">
            <input value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="Summary" hint="Shown to learners under the title.">
            <textarea rows={3} value={summary} onChange={(e) => setSummary(e.target.value)} />
          </Field>
          <div className="grid-2">
            <Field label="Category">
              <input value={category} onChange={(e) => setCategory(e.target.value)} placeholder="Onboarding, Safety, Compliance…" />
            </Field>
            <Field label="Pass mark (%)" hint="For quizzes without their own pass mark.">
              <input type="number" min={1} max={100} value={passMark} onChange={(e) => setPassMark(Number(e.target.value))} />
            </Field>
          </div>
          <label className="check">
            <input type="checkbox" checked={certificate} onChange={(e) => setCertificate(e.target.checked)} />
            Give a certificate when a learner finishes
          </label>
          <label className="check">
            <input type="checkbox" checked={sequential} onChange={(e) => setSequential(e.target.checked)} />
            Learners must take the steps in order
          </label>
          <label className="check">
            <input type="checkbox" checked={selfEnrol} onChange={(e) => setSelfEnrol(e.target.checked)} />
            Anyone can join this course themselves
          </label>
          {certificate && (
            <Field label="Certificate stays valid for (months)" hint="Leave empty if it never expires. Before it runs out, learners are reminded and the course is set again so they can renew.">
              <input type="number" min={1} max={120} value={validMonths} onChange={(e) => setValidMonths(e.target.value ? Number(e.target.value) : "")} />
            </Field>
          )}
          <fieldset className="lx-linker">
            <legend>Finish these first</legend>
            <p className="muted small">Learners can open this course only after they have finished every course ticked here.</p>
            <div className="lx-checks">
              {(all.data ?? [])
                .filter((x) => x.id !== course.id && x.status !== "archived")
                .map((x) => (
                  <label key={x.id}>
                    <input type="checkbox" checked={prereqs.includes(x.id)} onChange={() => setPrereqs(prereqs.includes(x.id) ? prereqs.filter((p) => p !== x.id) : [...prereqs, x.id])} />
                    {x.title}
                  </label>
                ))}
              {all.data && all.data.length <= 1 && <span className="muted small">There are no other courses yet.</span>}
            </div>
          </fieldset>
          <ErrorNotice error={save.error} />
          <div>
            <Button
              busy={save.busy}
              disabled={title.trim().length < 2}
              onClick={() =>
                void save.run(
                  () => api.patch<Course>(`/lms/courses/${course.id}`, { title: title.trim(), summary, category, pass_mark: passMark, certificate, sequential, self_enrol: selfEnrol, valid_months: certificate ? validMonths || null : null, prerequisite_ids: prereqs }),
                  (c) => {
                    onChange(c);
                    toast("Saved");
                  },
                )
              }
            >
              Save changes
            </Button>
          </div>
        </div>
      </Panel>
      <Panel title="Copy, archive or delete">
        <div className="row wrap">
          <Button variant="secondary" busy={other.busy} onClick={() => void other.run(() => api.post<Course>(`/lms/courses/${course.id}/duplicate`), (c) => navigate(`/learning/${c.id}`))}>
            Make a copy
          </Button>
          {course.status !== "archived" ? (
            <Button variant="secondary" busy={other.busy} onClick={() => void other.run(() => api.post<Course>(`/lms/courses/${course.id}/archive`), (c) => { onChange(c); toast("Archived"); })}>
              Archive
            </Button>
          ) : (
            <Button variant="secondary" busy={other.busy} onClick={() => void other.run(() => api.post<Course>(`/lms/courses/${course.id}/unpublish`), (c) => { onChange(c); toast("Restored as a draft"); })}>
              Restore as draft
            </Button>
          )}
          <Button variant="danger" onClick={() => setConfirmDelete(true)}>
            Delete
          </Button>
        </div>
        <p className="muted small" style={{ marginBottom: 0 }}>
          Archiving hides a course but keeps every result. A course can only be deleted if nobody has taken it.
        </p>
        <ErrorNotice error={other.error} />
      </Panel>
      {confirmDelete && (
        <Modal
          open
          title="Delete this course?"
          onClose={() => setConfirmDelete(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
                Keep it
              </Button>
              <Button variant="danger" busy={del.busy} onClick={() => void del.run(() => api.del(`/lms/courses/${course.id}`), () => navigate("/learning"))}>
                Delete course
              </Button>
            </>
          }
        >
          <p>“{course.title}” will be removed for good. This cannot be undone.</p>
          <ErrorNotice error={del.error} />
        </Modal>
      )}
    </div>
  );
}
