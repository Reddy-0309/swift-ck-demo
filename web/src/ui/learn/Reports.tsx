import { useState } from "react";
import { api, downloadFile } from "../../lib/api";
import {
  KIND_LABEL,
  dueLabel,
  percent,
  type CourseReport,
  type LearnerRow,
  type Overview,
} from "../../lib/lms";
import { useQuery } from "../../lib/useApi";
import { Button, Empty, ErrorNotice, Panel, Pill, SearchInput, Segmented, Stat, formatDate, personName, timeAgo } from "../kit";
import { ProgressBar } from "./CourseOutline";

const STATUS_PILL: Record<LearnerRow["status"], ["gray" | "blue" | "green" | "red", string]> = {
  not_started: ["gray", "Not started"],
  in_progress: ["blue", "In progress"],
  completed: ["green", "Completed"],
  overdue: ["red", "Overdue"],
};

export function LearnerStatus({ status }: { status: LearnerRow["status"] }) {
  const [tone, label] = STATUS_PILL[status];
  return <Pill tone={tone}>{label}</Pill>;
}

/** Twelve weeks of completions as bars. */
function Trend({ data }: { data: Overview["trend"] }) {
  const max = Math.max(1, ...data.map((d) => d.completed));
  return (
    <div className="lx-trend" role="img" aria-label={`Completions per week, last ${data.length} weeks`}>
      {data.map((d) => (
        <div key={d.week} className="lx-trend-col" title={`Week of ${formatDate(d.week, false)}: ${d.completed}`}>
          <span className="lx-trend-bar" style={{ height: `${(d.completed / max) * 100}%` }} />
          <span className="lx-trend-n num">{d.completed || ""}</span>
        </div>
      ))}
    </div>
  );
}

export function ReportsOverview({ onOpenCourse }: { onOpenCourse: (id: string) => void }) {
  const report = useQuery(() => api.get<Overview>("/lms/reports/overview"), []);
  const o = report.data;
  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={report.error} />
      {o && (
        <>
          <div className="stats auto">
            <Stat value={o.learners} label="Learners" sub={`${o.enrolments} enrolments`} />
            <Stat value={`${o.completion_rate}%`} label="Completion" sub={`${o.completed} finished`} />
            <Stat value={o.avg_score === null ? "—" : `${Math.round(o.avg_score)}%`} label="Average score" />
            <Stat value={o.overdue} label="Overdue" sub={o.overdue ? "Needs a nudge" : "All on track"} />
            <Stat value={o.certificates} label="Certificates" />
          </div>
          <div className="grid-2 lx-split">
            <Panel title="Completions each week">
              {o.completed === 0 ? <Empty title="No completions yet">Results appear as people finish courses.</Empty> : <Trend data={o.trend} />}
            </Panel>
            <Panel title="Needs attention">
              {o.attention.length === 0 ? (
                <Empty title="Nobody is overdue">Everyone with a due date is on track.</Empty>
              ) : (
                <ul className="plain-list">
                  {o.attention.map((a) => (
                    <li key={a.enrolment_id} className="lx-attn">
                      <span>
                        <strong>{personName(a.learner)}</strong>
                        <span className="muted small"> · {a.course}</span>
                      </span>
                      <span className="muted small">
                        {dueLabel(a.due_at)} · {a.progress}%
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
          <Panel title="By course" flush>
            {o.by_course.length === 0 ? (
              <Empty title="No courses yet" />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Course</th>
                      <th>Enrolled</th>
                      <th>Completed</th>
                      <th>Completion</th>
                      <th>Average score</th>
                      <th>Overdue</th>
                    </tr>
                  </thead>
                  <tbody>
                    {o.by_course.map((c) => (
                      <tr key={c.id} className="clickable" onClick={() => onOpenCourse(c.id)}>
                        <td>
                          <button type="button" className="link-btn" onClick={() => onOpenCourse(c.id)}>
                            {c.title}
                          </button>
                          {c.status !== "published" && (
                            <>
                              {" "}
                              <Pill>{c.status === "draft" ? "Draft" : "Archived"}</Pill>
                            </>
                          )}
                        </td>
                        <td className="num">{c.enrolled}</td>
                        <td className="num">{c.completed}</td>
                        <td>
                          <span className="lx-progress compact">
                            <ProgressBar value={c.completion_rate} label={`${c.title} completion`} />
                            <span className="num">{c.completion_rate}%</span>
                          </span>
                        </td>
                        <td className="num">{c.avg_score === null ? "—" : `${Math.round(c.avg_score)}%`}</td>
                        <td className="num">{c.overdue || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}

type Filter = "all" | LearnerRow["status"];

export function CourseResults({ courseId, onChanged }: { courseId: string; onChanged?: () => void }) {
  const report = useQuery(() => api.get<CourseReport>(`/lms/reports/courses/${courseId}`), [courseId]);
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const r = report.data;
  const learners = (r?.learners ?? []).filter((l) => (filter === "all" || l.status === filter) && l.name.toLowerCase().includes(q.toLowerCase()));
  const job = r?.on_the_job;

  async function act(path: string, method: "post" | "del") {
    await api[method](path);
    await report.reload();
    onChanged?.();
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={report.error} />
      {r && (
        <>
          <div className="stats auto">
            <Stat value={r.summary.enrolled} label="Enrolled" />
            <Stat value={r.summary.completed} label="Completed" sub={`${percent(r.summary.completed, r.summary.enrolled)}%`} />
            <Stat value={r.summary.overdue} label="Overdue" />
            {job && job.tasks.length > 0 && (
              <Stat value={job.completers ? `${percent(job.completers_using, job.completers)}%` : "—"} label="Use the guides at work" sub={`${job.lookups_30d} lookups in 30 days`} />
            )}
          </div>

          <Panel title="Where people get to" flush>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Step</th>
                    <th>Started</th>
                    <th>Finished</th>
                    <th>Average score</th>
                    <th>Average time</th>
                  </tr>
                </thead>
                <tbody>
                  {r.items.map((i) => (
                    <tr key={i.id}>
                      <td>
                        {i.title} <span className="muted small">{KIND_LABEL[i.kind]}</span>
                      </td>
                      <td className="num">{i.started}</td>
                      <td className="num">{i.completed}</td>
                      <td className="num">{i.avg_score === null ? "—" : `${Math.round(i.avg_score)}%`}</td>
                      <td className="num">{i.started ? `${i.avg_minutes} min` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          {r.questions.length > 0 && (
            <Panel title="Hardest questions" flush>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Question</th>
                      <th>Answered</th>
                      <th>Got it right</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.questions.map((x) => (
                      <tr key={`${x.item}-${x.id}`}>
                        <td>{x.prompt}</td>
                        <td className="num">{x.answered}</td>
                        <td>
                          <span className="lx-progress compact">
                            <ProgressBar value={x.correct_rate} label="Correct" />
                            <span className="num">{x.answered ? `${x.correct_rate}%` : "—"}</span>
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}

          <Panel
            title="Learners"
            actions={
              <Button variant="secondary" size="sm" icon="download" onClick={() => void downloadFile(`/lms/reports/courses/${courseId}/export.csv`, "results.csv")}>
                Download CSV
              </Button>
            }
            flush
          >
            <div className="lx-tools">
              <SearchInput value={q} onChange={setQ} placeholder="Search learners" />
              <Segmented
                label="Status"
                value={filter}
                onChange={setFilter}
                options={[
                  { id: "all", label: "All" },
                  { id: "in_progress", label: "In progress" },
                  { id: "overdue", label: "Overdue" },
                  { id: "completed", label: "Completed" },
                ]}
              />
            </div>
            {learners.length === 0 ? (
              <Empty title="No learners to show">{r.learners.length === 0 ? "Assign the course to see results here." : "Try another filter."}</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Learner</th>
                      <th>Status</th>
                      <th>Progress</th>
                      <th>Score</th>
                      <th>Due</th>
                      <th>Last active</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {learners.map((l) => (
                      <tr key={l.enrolment_id}>
                        <td>
                          {personName(l.name)}
                          {l.work_role && <span className="muted small"> · {l.work_role.replace(/_/g, " ")}</span>}
                        </td>
                        <td>
                          <LearnerStatus status={l.status} />
                        </td>
                        <td className="num">{l.progress}%</td>
                        <td className="num">{l.score === null ? "—" : `${Math.round(l.score)}%`}</td>
                        <td>{l.due_at ? formatDate(l.due_at, false) : "—"}</td>
                        <td>{l.last_activity_at ? timeAgo(l.last_activity_at) : "—"}</td>
                        <td className="row-actions">
                          <Button variant="ghost" size="sm" onClick={() => void act(`/lms/enrolments/${l.enrolment_id}/reset`, "post")}>
                            Reset
                          </Button>
                          <Button variant="ghost" size="sm" onClick={() => void act(`/lms/enrolments/${l.enrolment_id}`, "del")}>
                            Remove
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
