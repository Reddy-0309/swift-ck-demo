import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { certLabel, dueLabel, minutesLabel, type MyCourseRow, type MyCourses, type MyPath } from "../../lib/lms";
import type { Course } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { useField } from "../../layouts/FieldLayout";
import { Icon } from "../../ui/icons";
import { Button, ErrorNotice, Pill } from "../../ui/kit";
import { LearningPaths } from "../../ui/learn/MyPaths";
import { ProgressBar } from "../../ui/learn/CourseOutline";

function CourseCard({ c, action }: { c: MyCourseRow; action?: React.ReactNode }) {
  const due = c.status !== "completed" ? dueLabel(c.due_at) : null;
  const cert = certLabel(c.certificate_state, c.certificate_expires_at);
  const blocked = (c.blocked_by?.length ?? 0) > 0;
  return (
    <li className="lx-card">
      <Link to={`/field/course/${c.id}`} className="lx-card-main">
        <span className="lx-card-title">{c.title}</span>
        <span className="muted small">
          {c.steps} {c.steps === 1 ? "step" : "steps"} · {minutesLabel(c.minutes)}
          {c.category && ` · ${c.category}`}
        </span>
        {c.enrolled && c.status !== "completed" && (
          <span className="lx-progress">
            <ProgressBar value={c.progress} label={`${c.title} progress`} />
            <span className="num">{c.progress}%</span>
          </span>
        )}
        <span className="row wrap" style={{ gap: 6 }}>
          {due && <Pill tone={c.overdue ? "red" : "amber"}>{due}</Pill>}
          {c.status === "completed" && <Pill tone="green">Completed</Pill>}
          {c.status === "completed" && cert && <Pill tone={c.certificate_state === "expired" ? "red" : c.certificate_state === "expiring" ? "amber" : "gray"}>{cert}</Pill>}
          {blocked && <Pill tone="gray">Finish {c.blocked_by?.[0]?.title} first</Pill>}
          {c.status === "in_progress" && !due && <Pill tone="blue">In progress</Pill>}
        </span>
      </Link>
      {action ?? <Icon name="chevronRight" size={18} />}
    </li>
  );
}

/** The worker's learning: courses to do, ones they can join, and finished ones with certificates. */
export default function FieldCourse() {
  const { t, language } = useField();
  const learning = useQuery(() => api.get<MyCourses>("/learn/courses"), []);
  const programme = useQuery(() => api.get<Course>("/me/course"), []);
  const paths = useQuery(() => api.get<MyPath[]>("/learn/paths"), []);
  const join = useAction();
  const data = learning.data;
  const programmes = programme.data?.programmes ?? [];

  return (
    <>
      <h1>{t.myCourse}</h1>
      <ErrorNotice error={learning.error} />
      {data && data.assigned.length === 0 && data.completed.length === 0 && data.catalogue.length === 0 && (
        <p className="muted">Nothing has been assigned to you yet. Your manager will add courses here.</p>
      )}
      {(paths.data?.length ?? 0) > 0 && <LearningPaths paths={paths.data ?? []} />}
      {data && data.assigned.length > 0 && (
        <section aria-label="To do">
          <h2 className="lx-h2">To do</h2>
          <ul className="lx-cards">
            {data.assigned.map((c) => (
              <CourseCard key={c.id} c={c} />
            ))}
          </ul>
        </section>
      )}
      {data && data.catalogue.length > 0 && (
        <section aria-label="Available to join">
          <h2 className="lx-h2">Available to join</h2>
          <ul className="lx-cards">
            {data.catalogue.map((c) => (
              <CourseCard
                key={c.id}
                c={c}
                action={
                  <Button size="sm" busy={join.busy} onClick={() => void join.run(() => api.post(`/learn/courses/${c.id}/enrol`), () => void learning.reload())}>
                    Join
                  </Button>
                }
              />
            ))}
          </ul>
          <ErrorNotice error={join.error} />
        </section>
      )}
      {data && data.completed.length > 0 && (
        <section aria-label="Completed">
          <h2 className="lx-h2">Completed</h2>
          <ul className="lx-cards">
            {data.completed.map((c) => (
              <CourseCard
                key={c.id}
                c={c}
                action={
                  c.certificate_state === "expiring" || c.certificate_state === "expired" ? (
                    <Button size="sm" busy={join.busy} onClick={() => void join.run(() => api.post(`/learn/courses/${c.id}/renew`), () => void learning.reload())}>
                      Renew
                    </Button>
                  ) : c.certificate_id ? (
                    <Link className="btn btn-secondary btn-sm" to={`/field/certificate/${c.certificate_id}`}>
                      Certificate
                    </Link>
                  ) : undefined
                }
              />
            ))}
          </ul>
        </section>
      )}

      {programmes.map((p) => (
        <section key={p.code} aria-label={p.title}>
          <h2 className="lx-h2">Guides and practice for {p.title}</h2>
          <p className="muted small" style={{ marginTop: 0 }}>
            {t.courseIntro}
          </p>
          <ol className="modules">
            {p.modules.map((m, i) => (
              <li key={m.code} className="module-card">
                <div className="module-meta">
                  <span className="module-n">{i + 1}</span>
                  <span>
                    {t.module} {i + 1} · {m.minutes} {t.min}
                  </span>
                </div>
                <h2>{m.titles[language] ?? m.titles.en}</h2>
                <div className="module-links">
                  {m.open_tasks.map((task) => (
                    <Link key={task} className="module-link" to={`/field/guide?task=${encodeURIComponent(task)}`}>
                      <Icon name="book" size={18} />
                      <span>{t.openGuide}</span>
                      <Icon name="chevronRight" size={16} />
                    </Link>
                  ))}
                  {m.open_tasks.length === 0 && (
                    <span className="module-link pending">
                      <Icon name="history" size={18} />
                      <span>{t.guideComing}</span>
                    </span>
                  )}
                  {m.scenarios.map((x) => (
                    <Link key={x.id} className="module-link practice" to={`/field/practice?scenario=${x.id}&mode=guided`}>
                      <Icon name="target" size={18} />
                      <span>{t.practice}</span>
                      <Icon name="chevronRight" size={16} />
                    </Link>
                  ))}
                </div>
              </li>
            ))}
          </ol>
        </section>
      ))}
    </>
  );
}
