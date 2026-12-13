import { Link } from "react-router-dom";
import type { MyPath } from "../../lib/lms";
import { Icon } from "../icons";
import { ProgressBar } from "./CourseOutline";

/** The learner's learning paths: the courses in order, what is done, and what is waiting on what. */
export function LearningPaths({ paths, base = "/field/course" }: { paths: MyPath[]; base?: string }) {
  return (
    <section aria-label="Learning paths">
      <h2 className="lx-h2">Learning paths</h2>
      {paths.map((p) => (
        <article key={p.id} className="lx-pathcard">
          <h3>{p.title}</h3>
          <p className="muted small" style={{ margin: 0 }}>
            {p.done} of {p.total} {p.total === 1 ? "course" : "courses"} finished{p.sequential ? " · take them in order" : ""}
          </p>
          <div className="lx-progress" style={{ marginTop: 8 }}>
            <ProgressBar value={p.total ? Math.round((100 * p.done) / p.total) : 0} label={`${p.title} progress`} />
          </div>
          <ol className="lx-pathsteps">
            {p.courses.map((c, i) => {
              const blocked = (c.blocked_by?.length ?? 0) > 0;
              const done = c.status === "completed";
              const inner = (
                <>
                  <span className={`lx-mark ${done ? "done" : "todo"}`} aria-hidden>
                    {done ? <Icon name="check" size={16} /> : blocked ? <Icon name="lock" size={14} /> : i + 1}
                  </span>
                  <span>
                    {c.title}
                    {blocked && <span className="muted small"> · finish {c.blocked_by?.[0]?.title} first</span>}
                  </span>
                </>
              );
              return <li key={c.id}>{c.enrolled ? <Link to={`${base}/${c.id}`}>{inner}</Link> : <span className="locked">{inner}</span>}</li>;
            })}
          </ol>
        </article>
      ))}
    </section>
  );
}
