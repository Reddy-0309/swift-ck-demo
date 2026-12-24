import { useQuery } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Tag } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { client, unwrap } from "@/lib/api";
import { day, dayIn } from "@/lib/format";
import { direction, useI18n } from "@/lib/i18n";
import { Awards } from "./Awards";
import { CourseQuestions, Extras } from "./Extras";
import { ComingSessions } from "./LiveSession";
import { percent, StepStatus, useCourse, useLearnChange, useLearnKeys, type Course, type CourseDetail } from "./parts";
import { Survey } from "./Survey";

/** Today where the organisation is, because that is where a due date ends. */
function useToday() {
  const { org } = useMe();
  const [today] = useState(() => new Intl.DateTimeFormat("en-CA", { timeZone: org.timezone, dateStyle: "short" }).format(new Date()));
  return today;
}

function Dates({ course }: { course: Course }) {
  const { t, language } = useI18n();
  const { org } = useMe();
  const today = useToday();
  if (course.completed_at) return <p className="text-sm text-muted">{t("learn.finished", { date: dayIn(course.completed_at, org.timezone, language) })}</p>;
  if (!course.due_on) return null;
  const late = course.due_on < today;
  return (
    <p className={`flex items-center gap-1.5 text-sm font-semibold ${late ? "text-danger" : "text-ink"}`}>
      <CalendarClock aria-hidden className="size-4 shrink-0" />
      {t(late ? "learn.overdue" : "learn.due", { date: day(course.due_on, language) })}
    </p>
  );
}

function Progress({ course }: { course: Course }) {
  const { t } = useI18n();
  const text = t("learn.steps", { done: course.steps_done, total: course.steps });
  if (course.steps === 0) return null;
  return (
    <div className="grid gap-1">
      <progress value={course.steps_done} max={course.steps} aria-label={text} className="progress" />
      <p aria-hidden className="text-sm text-muted">
        {text}
      </p>
    </div>
  );
}

function CourseRow({ course }: { course: Course }) {
  const enrolled = course.status !== "available";
  return (
    <li className="grid gap-2 py-4 first:pt-0 last:pb-0 sm:grid-cols-[1fr_14rem] sm:gap-6">
      <div className="min-w-0">
        <h3 className="text-lg font-semibold">
          <Link to={`/learn/${course.id}`} className="flex min-h-11 items-center">
            <In language={course.language}>{course.title}</In>
          </Link>
        </h3>
        <p lang={course.language} dir={direction(course.language)} className="max-w-prose">
          {course.description}
        </p>
      </div>
      {enrolled && (
        <div className="grid content-start gap-2">
          <Dates course={course} />
          <Progress course={course} />
        </div>
      )}
    </li>
  );
}

export function LearnHome() {
  const { t } = useI18n();
  const key = useLearnKeys();
  const home = useQuery({ queryKey: key("home"), queryFn: ({ signal }) => unwrap(client.GET("/api/learn", { signal })) });
  return (
    <Page title={t("nav.learn")}>
      {home.error && <ErrorNotice error={home.error} onRetry={() => void home.refetch()} />}
      {home.isPending && <Loading />}
      {home.data && (
        <>
          <Panel title={t("learn.mine")}>
            {home.data.mine.length === 0 ? (
              <p>{t("learn.none")}</p>
            ) : (
              <ul className="divide-y divide-line">
                {home.data.mine.map((c) => (
                  <CourseRow key={c.id} course={c} />
                ))}
              </ul>
            )}
          </Panel>
          <ComingSessions />
          {home.data.catalogue.length > 0 && (
            <Panel title={t("learn.catalogue")}>
              <ul className="divide-y divide-line">
                {home.data.catalogue.map((c) => (
                  <CourseRow key={c.id} course={c} />
                ))}
              </ul>
            </Panel>
          )}
          <Extras />
          <Awards />
        </>
      )}
    </Page>
  );
}

/** One button that moves the person on: join, start, or go to the next open step. */
function MoveOn({ course }: { course: CourseDetail }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const params = { path: { course_id: course.id } };
  const next = course.content.find((s) => s.status === "started") ?? course.content.find((s) => s.status === "open") ?? course.content[0];
  const go = useLearnChange<unknown>();
  if (course.waits_for.length > 0) return null;
  if (course.status === "available") {
    return (
      <>
        <ErrorNotice error={go.error} />
        <Button kind="primary" busy={go.isPending} onClick={() => go.mutate(() => unwrap(client.POST("/api/learn/courses/{course_id}/join", { params })))}>
          {t("learn.join")}
        </Button>
      </>
    );
  }
  if (!next || course.status === "done") return null;
  const open = () => void navigate(`/learn/${course.id}/${next.id}`);
  if (course.status === "started") {
    return (
      <Button kind="primary" onClick={open}>
        {t("learn.continue")}
      </Button>
    );
  }
  return (
    <>
      <ErrorNotice error={go.error} />
      <Button
        kind="primary"
        busy={go.isPending}
        onClick={() =>
          // Starting fixes the version, so ask for the steps again before opening one.
          go.mutate(async () => {
            await unwrap(client.POST("/api/learn/courses/{course_id}/start", { params }));
            const now = await unwrap(client.GET("/api/learn/courses/{course_id}", { params }));
            const first = now.content.find((s) => s.status === "open");
            if (first) await navigate(`/learn/${course.id}/${first.id}`);
          })
        }
      >
        {t("learn.start")}
      </Button>
    </>
  );
}

function Steps({ course }: { course: CourseDetail }) {
  const { t } = useI18n();
  const running = course.status === "started" || course.status === "done";
  return (
    <ol className="divide-y divide-line">
      {course.content.map((s, i) => (
        <li key={s.id} className="flex gap-3 py-3 first:pt-0 last:pb-0">
          <span className="min-w-6 pt-2 text-end font-bold tabular-nums">
            <bdi>{i + 1}</bdi>
          </span>
          <div className="min-w-0 grow">
            <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-1">
              {running && s.status !== "locked" ? (
                <Link to={`/learn/${course.id}/${s.id}`} className="inline-flex min-h-11 items-center font-semibold">
                  <In language={course.language}>{s.title}</In>
                </Link>
              ) : (
                <span className="font-semibold">
                  <In language={course.language}>{s.title}</In>
                </span>
              )}
              {running && <StepStatus status={s.status} />}
            </div>
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
              <span>{t(`kind.${s.kind}`)}</span>
              {s.minutes > 0 && <span>{t("learn.minutes", { n: s.minutes })}</span>}
              {s.best_score !== null && <span>{t("learn.score", { percent: percent(s.best_score) })}</span>}
              {!s.required && <Tag>{t("learn.optional")}</Tag>}
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}

export function CoursePage() {
  const { courseId = "" } = useParams();
  const { t } = useI18n();
  const query = useCourse(courseId);
  const course = query.data;
  return (
    <Page
      title={course?.title ?? t("nav.learn")}
      language={course?.language}
      actions={
        <Link to="/learn" className="btn">
          {t("learn.back")}
        </Link>
      }
    >
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {course && (
        <>
          <Panel>
            {course.description && (
              <p lang={course.language} dir={direction(course.language)} className="max-w-prose">
                {course.description}
              </p>
            )}
            <Dates course={course} />
            {course.status !== "available" && <Progress course={course} />}
            {course.waits_for.length > 0 && (
              <Notice>
                <p>{t("learn.waits")}</p>
                <ul>
                  {course.waits_for.map((c) => (
                    <li key={c.id}>
                      <Link to={`/learn/${c.id}`} className="inline-flex min-h-11 items-center">
                        <In language={c.language}>{c.title}</In>
                      </Link>
                    </li>
                  ))}
                </ul>
              </Notice>
            )}
            {course.nudged_at && <Notice>{t("learn.nudged")}</Notice>}
            {course.newer_version && <Notice>{t("learn.newer")}</Notice>}
            <div className="flex flex-wrap gap-3">
              <MoveOn course={course} />
            </div>
          </Panel>
          {course.status === "done" && <Survey course={course} />}
          <Panel title={t("learn.parts")}>
            <Steps course={course} />
          </Panel>
          {course.status !== "available" && <CourseQuestions courseId={course.id} />}
        </>
      )}
    </Page>
  );
}
