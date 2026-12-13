import { useState } from "react";
import { api, downloadFile } from "../../lib/api";
import {
  KIND_LABEL,
  STUCK_LABEL,
  dueLabel,
  percent,
  toCsv,
  type CertDue,
  type CourseReport,
  type LearnerRow,
  type Overview,
  type QuestionStat,
  type StuckReport,
  type StuckRow,
} from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Button, Empty, ErrorNotice, Panel, Pill, SearchInput, Segmented, Stat, formatDate, personName, timeAgo, useToast } from "../kit";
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
const shortDay = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

function Trend({ data }: { data: Overview["trend"] }) {
  const max = Math.max(1, ...data.map((d) => d.completed));
  return (
    <div className="lx-trend" role="img" aria-label={`Completions per week, last ${data.length} weeks`}>
      {data.map((d, i) => (
        <div key={d.week} className="lx-trend-col" title={`Week of ${formatDate(d.week, false)}: ${d.completed}`}>
          <span className="lx-trend-bar" style={{ height: `${(d.completed / max) * 100}%` }} />
          <span className="lx-trend-n num">{d.completed || ""}</span>
          <span className="lx-trend-w">{i % 3 === 0 || i === data.length - 1 ? shortDay(d.week) : ""}</span>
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
              <div className="table-wrap" tabIndex={0}>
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
            <div className="table-wrap" tabIndex={0}>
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

          {r.questions.length > 0 && <QuestionAnalysis questions={r.questions} />}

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
              <div className="table-wrap" tabIndex={0}>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Learner</th>
                      <th>Status</th>
                      <th>Progress</th>
                      <th>Score</th>
                      <th>Due</th>
                      <th>Last active</th>
                      <th><span className="sr-only">Actions</span></th>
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

// ---------------------------------------------------------------- questions

const FLAG: Record<NonNullable<QuestionStat["flag"]>, [string, "red" | "amber" | "gray", string]> = {
  check_key: ["Check the answer key", "red", "More people choose one wrong answer than the right one. The question or its marked answer may be wrong."],
  hard: ["Hard", "amber", "Fewer than half got this right in the end. The teaching before it may need work."],
  easy: ["Very easy", "gray", "Nearly everyone got it right first time. It may not be testing anything."],
};

/** How each quiz question went: who got it right, which wrong answer drew people, and whether the key may be at fault. */
export function QuestionAnalysis({ questions }: { questions: QuestionStat[] }) {
  const rows = [...questions].sort((a, b) => (a.answered === 0 ? 1 : 0) - (b.answered === 0 ? 1 : 0) || a.correct_rate - b.correct_rate);
  return (
    <Panel title="Question by question">
      <p className="muted small" style={{ marginTop: 0 }}>
        Sorted hardest first. The bars show how many people chose each answer on their last try.
      </p>
      {rows.map((q) => {
        const flag = q.flag ? FLAG[q.flag] : null;
        return (
          <section key={`${q.item}-${q.id}`} className="lx-qstat" aria-label={q.prompt}>
            <div className="row wrap" style={{ justifyContent: "space-between", gap: 8 }}>
              <strong>{q.prompt}</strong>
              {flag && <Pill tone={flag[1]}>{flag[0]}</Pill>}
            </div>
            <p className="muted small" style={{ margin: "2px 0 6px" }}>
              {q.item} · {q.answered} {q.answered === 1 ? "answer" : "answers"}
              {q.answered > 0 && ` · ${q.correct_rate}% right in the end${q.first_try_rate !== null ? `, ${q.first_try_rate}% first time` : ""}`}
            </p>
            {q.answered > 0 &&
              q.options.map((o) => (
                <div key={o.id} className={`lx-optbar ${o.correct ? "right" : "wrong"}`}>
                  <span>
                    {o.text}
                    {o.correct && <span className="sr-only"> (correct answer)</span>}
                    {o.correct && (
                      <span aria-hidden className="muted small">
                        {" "}
                        ✓
                      </span>
                    )}
                  </span>
                  <ProgressBar value={o.chosen_pct} label={`${o.text}: ${o.chosen_pct}% chose this`} />
                  <span className="num">{o.chosen_pct}%</span>
                </div>
              ))}
            {flag && <p className="small" style={{ margin: "6px 0 0" }}>{flag[2]}{q.flag !== "easy" && q.top_wrong ? ` Most common wrong answer: “${q.top_wrong}” (${q.top_wrong_pct}%).` : ""}</p>}
          </section>
        );
      })}
    </Panel>
  );
}

// ---------------------------------------------------------------- who is stuck

type StuckFilter = "all" | StuckRow["reason"];

export function StuckView() {
  const report = useQuery(() => api.get<StuckReport>("/lms/reports/stuck"), []);
  const [filter, setFilter] = useState<StuckFilter>("all");
  const [sent, setSent] = useState<string[]>([]);
  const nudge = useAction();
  const toast = useToast();
  const data = report.data;
  const rows = (data?.people ?? []).filter((p) => filter === "all" || p.reason === filter);
  const total = data?.people.length ?? 0;

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={report.error ?? nudge.error} />
      {data && total === 0 && <Empty title="Nobody is stuck">Everyone is moving, finished, or not due yet.</Empty>}
      {data && total > 0 && (
        <>
          <div className="stats auto">
            {(Object.keys(STUCK_LABEL) as StuckRow["reason"][]).map((k) => (
              <Stat key={k} value={data.counts[k] ?? 0} label={STUCK_LABEL[k]} />
            ))}
          </div>
          <Panel
            title="Who needs help"
            actions={
              <span className="row wrap" style={{ gap: 6 }}>
                <Segmented
                  label="Reason"
                  value={filter}
                  onChange={setFilter}
                  options={[{ id: "all", label: "All" }, ...(Object.keys(STUCK_LABEL) as StuckRow["reason"][]).filter((k) => data.counts[k]).map((k) => ({ id: k, label: STUCK_LABEL[k] }))]}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  icon="download"
                  onClick={() => {
                    const csv = toCsv([["Name", "Job", "Course", "Reason", "Detail"], ...data.people.map((p) => [personName(p.learner), p.work_role ?? "", p.course, STUCK_LABEL[p.reason], p.detail])]);
                    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = "who-is-stuck.csv";
                    a.click();
                    setTimeout(() => URL.revokeObjectURL(url), 5000);
                  }}
                >
                  Download CSV
                </Button>
              </span>
            }
            flush
          >
            <div className="table-wrap" tabIndex={0}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Learner</th>
                    <th>Course</th>
                    <th>Why</th>
                    <th>Progress</th>
                    <th><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.enrolment_id}>
                      <td>
                        {personName(p.learner)}
                        {p.work_role && <span className="muted small"> · {p.work_role.replace(/_/g, " ")}</span>}
                      </td>
                      <td>{p.course}</td>
                      <td>
                        <Pill tone={p.reason === "quiz_failed" || p.reason === "overdue" ? "red" : "amber"}>{STUCK_LABEL[p.reason]}</Pill>
                        <span className="muted small" style={{ display: "block" }}>
                          {p.detail}
                        </span>
                      </td>
                      <td className="num">{p.progress}%</td>
                      <td className="row-actions">
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={!p.email || sent.includes(p.enrolment_id)}
                          title={p.email ? undefined : "This person has no email address"}
                          onClick={() =>
                            void nudge.run(
                              () => api.post(`/lms/enrolments/${p.enrolment_id}/nudge`),
                              () => {
                                setSent([...sent, p.enrolment_id]);
                                toast(`Reminder sent to ${personName(p.learner)}`);
                              },
                            )
                          }
                        >
                          {sent.includes(p.enrolment_id) ? "Reminded" : "Remind"}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- certificates

export function CertificatesView() {
  const report = useQuery(() => api.get<{ certificates: CertDue[] }>("/lms/reports/certificates?days=90"), []);
  const renew = useAction();
  const toast = useToast();
  const rows = report.data?.certificates ?? [];
  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={report.error ?? renew.error} />
      {report.data && rows.length === 0 && (
        <Empty title="No certificates are due">Certificates that expire in the next 90 days, or already have, are listed here. Set how long a certificate lasts in the course’s Settings.</Empty>
      )}
      {rows.length > 0 && (
        <Panel title="Expiring and expired" flush>
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Learner</th>
                  <th>Course</th>
                  <th>Expires</th>
                  <th><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.certificate_id}>
                    <td>{personName(c.learner)}</td>
                    <td>{c.course}</td>
                    <td>
                      <Pill tone={c.state === "expired" ? "red" : "amber"}>{c.state === "expired" ? "Expired" : `In ${c.days} days`}</Pill>
                      <span className="muted small" style={{ display: "block" }}>
                        {formatDate(c.expires_at, false)}
                      </span>
                    </td>
                    <td className="row-actions">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() =>
                          void renew.run(
                            () => api.post(`/lms/enrolments/${c.enrolment_id}/renew`),
                            () => {
                              toast(`Renewal set for ${personName(c.learner)}`);
                              void report.reload();
                            },
                          )
                        }
                      >
                        Start renewal
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}
