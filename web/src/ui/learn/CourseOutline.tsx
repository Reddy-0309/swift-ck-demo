import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { certLabel, dueLabel, minutesLabel, stepLabel, type MyCourse, type MyStep } from "../../lib/lms";
import { useQuery } from "../../lib/useApi";
import { Icon, type IconName } from "../icons";
import { Button, ErrorNotice, Notice, Pill } from "../kit";
import { useAction } from "../../lib/useApi";

const KIND_ICON: Record<MyStep["kind"], IconName> = { lesson: "book", quiz: "checklist", link: "globe", video: "play", package: "layers" };

export function ProgressBar({ value, label }: { value: number; label?: string }) {
  return (
    <div className="lx-bar" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} aria-label={label ?? "Progress"}>
      <span style={{ width: `${value}%` }} />
    </div>
  );
}

export function GuideChips({ guides, href }: { guides: MyStep["guides"]; href?: (task: string) => string }) {
  if (guides.length === 0) return null;
  return (
    <div className="lx-guides">
      {guides.map((g) =>
        g.available && href ? (
          <Link key={g.task_id} to={href(g.task_id)} className="lx-guide">
            <Icon name="book" size={14} />
            {g.label}
          </Link>
        ) : (
          <span key={g.task_id} className={`lx-guide${g.available ? "" : " off"}`} title={g.available ? undefined : "No approved guide for your job yet"}>
            <Icon name="book" size={14} />
            {g.label}
          </span>
        ),
      )}
    </div>
  );
}

/** One course for a learner: progress, the steps in order, and the approved guides each step links to. */
export function CourseOutline({
  courseId,
  base,
  guideHref,
  backTo,
  certificateHref,
}: {
  courseId: string;
  base: string;
  guideHref?: (task: string) => string;
  backTo: string;
  certificateHref?: (id: string) => string;
}) {
  const course = useQuery(() => api.get<MyCourse>(`/learn/courses/${courseId}`), [courseId]);
  const c = course.data;
  const due = c && c.status !== "completed" ? dueLabel(c.due_at) : null;
  const renew = useAction();
  const cert = c ? certLabel(c.certificate_state, c.certificate_expires_at) : null;
  const canRenew = !!c && (c.certificate_state === "expiring" || c.certificate_state === "expired") && c.status === "completed";
  const next = c?.items.find((s) => s.id === c.next_item_id);

  return (
    <div className="lx">
      <Link to={backTo} className="lx-back">
        <Icon name="chevronLeft" size={16} />
        All courses
      </Link>
      <ErrorNotice error={course.error ?? renew.error} />
      {c && (c.blocked_by?.length ?? 0) > 0 && (
        <Notice tone="warn">
          Finish {c.blocked_by?.map((b, i, all) => (
            <span key={b.id}>
              <Link to={`${base.replace(/\/course\/.*/, "/course")}/${b.id}`}>{b.title}</Link>
              {i < all.length - 2 ? ", " : i === all.length - 2 ? " and " : ""}
            </span>
          ))}{" "}
          first. This course opens afterwards.
        </Notice>
      )}
      {c && (
        <>
          <header className="lx-head">
            <h1>{c.title}</h1>
            {c.summary && <p className="muted">{c.summary}</p>}
            <div className="lx-meta">
              <span>
                {c.steps} {c.steps === 1 ? "step" : "steps"} · {minutesLabel(c.minutes)}
              </span>
              {due && <Pill tone={c.overdue ? "red" : "amber"}>{due}</Pill>}
              {c.status === "completed" && <Pill tone="green">Completed</Pill>}
              {cert && <Pill tone={c.certificate_state === "valid" ? "gray" : c.certificate_state === "expired" ? "red" : "amber"}>{cert}</Pill>}
            </div>
            <div className="lx-progress">
              <ProgressBar value={c.progress} label={`${c.title} progress`} />
              <span className="num">{c.progress}%</span>
            </div>
            <div className="row wrap">
              {next && (
                <Link className="btn btn-lg" to={`${base}/${next.id}`}>
                  {c.progress > 0 ? "Continue" : "Start"}: {next.title}
                  <Icon name="chevronRight" size={16} />
                </Link>
              )}
              {c.certificate_id && certificateHref && (
                <Link className="btn btn-secondary btn-lg" to={certificateHref(c.certificate_id)}>
                  <Icon name="shield" size={16} />
                  View certificate
                </Link>
              )}
              {canRenew && (
                <Button
                  size="lg"
                  variant="secondary"
                  busy={renew.busy}
                  onClick={() => void renew.run(() => api.post(`/learn/courses/${c.id}/renew`), () => void course.reload())}
                >
                  Renew this course
                </Button>
              )}
            </div>
          </header>
          <ol className="lx-steps">
            {c.items.map((s, i) => {
              const inner = (
                <>
                  <span className={`lx-mark ${s.state}`} aria-hidden>
                    {s.state === "done" ? <Icon name="check" size={16} /> : s.locked ? <Icon name="lock" size={14} /> : i + 1}
                  </span>
                  <span className="lx-step-main">
                    <strong>{s.title}</strong>
                    <span className="muted small">
                      <Icon name={KIND_ICON[s.kind]} size={13} /> {stepLabel(s)} · {minutesLabel(s.minutes)}
                      {!s.required && " · Optional"}
                      {s.score !== null && ` · Score ${Math.round(s.score)}%`}
                    </span>
                  </span>
                  {!s.locked && <Icon name="chevronRight" size={16} />}
                </>
              );
              return (
                <li key={s.id} className={`lx-step${s.locked ? " locked" : ""}`}>
                  {s.locked ? <div className="lx-step-row">{inner}</div> : <Link className="lx-step-row" to={`${base}/${s.id}`}>{inner}</Link>}
                  <GuideChips guides={s.guides} href={guideHref} />
                </li>
              );
            })}
          </ol>
        </>
      )}
    </div>
  );
}
