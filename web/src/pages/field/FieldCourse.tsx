import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import type { Course } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { useField } from "../../layouts/FieldLayout";
import { Icon } from "../../ui/icons";
import { ErrorNotice } from "../../ui/kit";

/** The worker's e-learning course, with the approved guides and practice linked from each module. */
export default function FieldCourse() {
  const { t, language } = useField();
  const course = useQuery(() => api.get<Course>("/me/course"), []);
  const programmes = course.data?.programmes ?? [];

  return (
    <>
      <h1>{t.myCourse}</h1>
      <ErrorNotice error={course.error} />
      {course.data && programmes.length === 0 && <p className="muted">{t.noTasks}</p>}
      {programmes.map((p) => (
        <div key={p.code}>
          <p className="course-title">{p.title}</p>
          <p className="muted" style={{ margin: "2px 0 20px" }}>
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
                <p className="module-lms">
                  <Icon name="course" size={16} />
                  {t.inLms}
                </p>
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
        </div>
      ))}
    </>
  );
}
