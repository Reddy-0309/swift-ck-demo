import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import { STANDARD_LABEL, minutesLabel, percent, type Course, type CourseRow } from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, Empty, ErrorNotice, Field, Modal, PageHeader, Pill, SearchInput, Segmented, Tabs } from "../../ui/kit";
import { ProgressBar } from "../../ui/learn/CourseOutline";
import { GroupsTab } from "../../ui/learn/Groups";
import { MessagesTab } from "../../ui/learn/Messages";
import { PathsTab } from "../../ui/learn/Paths";
import { CertificatesView, ReportsOverview, StuckView } from "../../ui/learn/Reports";

type Filter = "all" | "published" | "draft" | "archived";
type View = "courses" | "paths" | "groups" | "results" | "messages";
type ResultsView = "overview" | "stuck" | "certificates";

const STATUS: Record<CourseRow["status"], [string, "green" | "gray" | "amber"]> = {
  published: ["Live", "green"],
  draft: ["Draft", "gray"],
  archived: ["Archived", "amber"],
};

function NewCourseDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (c: Course) => void }) {
  const [title, setTitle] = useState("");
  const [programme, setProgramme] = useState("");
  const programmes = useQuery(() => api.get<{ code: string; title: string }[]>("/programmes"), []);
  const action = useAction<Course>();
  const create = () =>
    void action.run(
      () => (programme ? api.post<Course>(`/lms/from-programme/${encodeURIComponent(programme)}`) : api.post<Course>("/lms/courses", { title: title.trim() })),
      onCreated,
    );
  return (
    <Modal
      open
      title="New course"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button busy={action.busy} disabled={!programme && title.trim().length < 2} onClick={create}>
            Create course
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Course title">
          <input value={title} onChange={(e) => setTitle(e.target.value)} disabled={!!programme} autoFocus />
        </Field>
        {(programmes.data?.length ?? 0) > 0 && (
          <Field label="Or start from a programme" hint="Makes one lesson for each module, already linked to the approved guides it teaches.">
            <select value={programme} onChange={(e) => setProgramme(e.target.value)}>
              <option value="">Start from scratch</option>
              {programmes.data?.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.title}
                </option>
              ))}
            </select>
          </Field>
        )}
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function KindIcons({ course }: { course: CourseRow }) {
  const names: Record<CourseRow["kinds"][number], string> = { lesson: "Lessons", quiz: "Quiz", link: "Links", video: "Video", package: "Hosted packages" };
  return <span className="muted small">{course.kinds.map((k) => names[k]).join(" · ") || "No steps yet"}</span>;
}

export default function Learning() {
  const { currentOrg, can } = useSession();
  const navigate = useNavigate();
  const courses = useQuery(() => api.get<CourseRow[]>("/lms/courses"), [currentOrg?.key]);
  const [view, setView] = useState<View>("courses");
  const [resultsView, setResultsView] = useState<ResultsView>("overview");
  const manage = can("lms.manage");
  const report = can("lms.report");
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const rows = (courses.data ?? []).filter((c) => (filter === "all" ? c.status !== "archived" : c.status === filter) && c.title.toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="page">
      <PageHeader
        title="Learning"
        subtitle={`Host ${currentOrg?.short_name ?? "your"} courses, assign them, and see who has finished. SCORM, xAPI and cmi5 packages run right here.`}
        actions={
          <Button icon="plus" onClick={() => setCreating(true)}>
            New course
          </Button>
        }
      />
      <Tabs
        value={view}
        onChange={setView}
        tabs={[
          { id: "courses" as const, label: "Courses", count: courses.data?.filter((c) => c.status !== "archived").length },
          ...(manage ? [{ id: "paths" as const, label: "Paths" }, { id: "groups" as const, label: "Groups" }] : []),
          ...(report ? [{ id: "results" as const, label: "Results" }] : []),
          ...(manage ? [{ id: "messages" as const, label: "Reminders" }] : []),
        ]}
      />
      {view === "paths" && <PathsTab />}
      {view === "groups" && <GroupsTab />}
      {view === "messages" && <MessagesTab />}
      {view === "results" && (
        <>
          <div className="lx-tools">
            <Segmented
              label="Results view"
              value={resultsView}
              onChange={setResultsView}
              options={[
                { id: "overview", label: "Overview" },
                { id: "stuck", label: "Who is stuck" },
                { id: "certificates", label: "Certificates" },
              ]}
            />
          </div>
          {resultsView === "overview" && <ReportsOverview onOpenCourse={(id) => navigate(`/learning/${id}`)} />}
          {resultsView === "stuck" && <StuckView />}
          {resultsView === "certificates" && <CertificatesView />}
        </>
      )}
      {view === "courses" && (
        <>
          <ErrorNotice error={courses.error} />
          <div className="lx-tools">
            <SearchInput value={q} onChange={setQ} placeholder="Search courses" />
            <Segmented
              label="Show"
              value={filter}
              onChange={setFilter}
              options={[
                { id: "all", label: "All" },
                { id: "published", label: "Live" },
                { id: "draft", label: "Drafts" },
                { id: "archived", label: "Archived" },
              ]}
            />
          </div>
          {courses.data && rows.length === 0 && (
            <Empty
              title={courses.data.length === 0 ? "No courses yet" : "No courses match"}
              action={
                courses.data.length === 0 ? (
                  <Button icon="plus" onClick={() => setCreating(true)}>
                    Create the first course
                  </Button>
                ) : undefined
              }
            >
              {courses.data.length === 0 ? "Build a course from lessons and quizzes, or upload a SCORM, xAPI or cmi5 package from your authoring tool." : "Try another search or filter."}
            </Empty>
          )}
          <ul className="lx-courselist">
            {rows.map((c) => {
              const [label, tone] = STATUS[c.status];
              return (
                <li key={c.id}>
                  <button type="button" className="lx-course" onClick={() => navigate(`/learning/${c.id}`)}>
                    <span className="lx-course-main">
                      <span className="lx-course-title">
                        {c.title} <Pill tone={tone}>{label}</Pill>
                        {c.self_enrol && <Pill tone="blue">Open to join</Pill>}
                      </span>
                      <span className="muted small">
                        {c.category && `${c.category} · `}
                        {c.steps} {c.steps === 1 ? "step" : "steps"} · {minutesLabel(c.minutes)} · <KindIcons course={c} />
                      </span>
                    </span>
                    <span className="lx-course-stat">
                      {c.status === "published" ? (
                        <>
                          <span className="num">
                            {c.completed} of {c.enrolled}
                          </span>
                          <span className="lx-progress compact">
                            <ProgressBar value={percent(c.completed, c.enrolled)} label={`${c.title} completion`} />
                          </span>
                          <span className="muted small">finished</span>
                        </>
                      ) : (
                        <span className="muted small">Not live</span>
                      )}
                    </span>
                    <Icon name="chevronRight" size={18} />
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="muted small" style={{ marginTop: 16 }}>
            Hosted packages: {Object.values(STANDARD_LABEL).join(", ")}.
          </p>
        </>
      )}
      {creating && <NewCourseDialog onClose={() => setCreating(false)} onCreated={(c) => navigate(`/learning/${c.id}`)} />}
    </div>
  );
}
