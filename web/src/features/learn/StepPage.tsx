import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { Suspense, lazy } from "react";
import { Link, useParams } from "react-router";
import { HazardCard } from "@/design/HazardCard";
import { Button, ErrorNotice, Loading, Notice, Page, Panel } from "@/design/ui";
import { In, Isolated } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { direction, isLanguage, useI18n } from "@/lib/i18n";
import { Assignment } from "./Assignment";
import { PackageFrame } from "./PackageFrame";
import { LiveSession } from "./LiveSession";
import { Quiz } from "./Quiz";
import { useCourse, useLearnChange, useLearnKeys, type Content, type CourseDetail, type StepPath } from "./parts";

// The player is large, and most steps have no video.
const VideoStep = lazy(() => import("./VideoPlayer").then((m) => ({ default: m.VideoStep })));

function Lesson({ parts, language }: { parts: Schemas["LessonPart"][]; language: string }) {
  const words = (text: string) => <Isolated text={text} language={language} />;
  return (
    <div lang={language} dir={direction(language)} className="grid max-w-prose gap-4">
      {parts.map((p, i) => {
        if (p.type === "heading") return <h2 key={i}>{words(p.text)}</h2>;
        if (p.type === "list") {
          return (
            <div key={i}>
              {p.text && <p>{words(p.text)}</p>}
              <ul className="ms-6 list-disc">
                {p.items.map((x, j) => (
                  <li key={j}>{words(x)}</li>
                ))}
              </ul>
            </div>
          );
        }
        if (p.type === "warning") {
          return (
            <HazardCard key={i} kind="warning" language={isLanguage(language) ? language : "en"} textLanguage={language}>
              <p>{words(p.text)}</p>
            </HazardCard>
          );
        }
        if (p.type === "image" && p.image) return <img key={i} src={p.image} alt={p.text} className="h-auto max-w-full rounded-md" />;
        return (
          <p key={i} className={p.type === "note" ? "border-s-4 border-control ps-3" : undefined}>
            {words(p.text)}
          </p>
        );
      })}
    </div>
  );
}

function Confirm({ path, label }: { path: StepPath; label: string }) {
  const done = useLearnChange<unknown>();
  return (
    <>
      <ErrorNotice error={done.error} />
      <div>
        <Button
          kind="primary"
          busy={done.isPending}
          onClick={() => done.mutate(() => unwrap(client.POST("/api/learn/courses/{course_id}/steps/{step_id}/done", { params: { path } })))}
        >
          {label}
        </Button>
      </div>
    </>
  );
}

function Body({ content, course, path }: { content: Content; course: CourseDetail; path: StepPath }) {
  const { t } = useI18n();
  if (content.lesson) {
    return (
      <Panel>
        <Lesson parts={content.lesson} language={course.language} />
        {!content.done && <Confirm path={path} label={t("learn.read")} />}
      </Panel>
    );
  }
  if (content.link) {
    return (
      <Panel>
        {content.link.note && (
          <p lang={course.language} dir={direction(course.language)}>
            {content.link.note}
          </p>
        )}
        <p>
          <a href={content.link.url} target="_blank" rel="noreferrer noopener" className="btn">
            <ExternalLink aria-hidden className="size-5" />
            {t("learn.openLink")}
          </a>
        </p>
        {!content.done && <Confirm path={path} label={t("learn.linkDone")} />}
      </Panel>
    );
  }
  if (content.quiz) return <Quiz key={content.id} quiz={content.quiz} done={content.done} language={course.language} path={path} />;
  if (content.kind === "assignment") return <Assignment content={content} language={course.language} path={path} />;
  if (content.kind === "session") return <LiveSession content={content} language={course.language} path={path} />;
  if (content.kind === "package") return <PackageFrame content={content} path={path} />;
  return (
    <Suspense fallback={<Loading />}>
      <VideoStep path={path} language={course.language} />
    </Suspense>
  );
}

function Guides({ links }: { links: Schemas["GuideLink"][] }) {
  const { t } = useI18n();
  if (links.length === 0) return null;
  return (
    <Panel title={t("learn.guides")}>
      <ul>
        {links.map((g) => (
          <li key={g.key}>
            <Link to={`/field/${encodeURIComponent(g.key)}`} className="flex min-h-11 items-center">
              <In language={g.language}>{g.title}</In>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

/** Says that the step is finished and shows the way on. */
function Finished({ course, stepId }: { course: CourseDetail; stepId: string }) {
  const { t } = useI18n();
  const at = course.content.findIndex((s) => s.id === stepId);
  const next = course.content.slice(at + 1).find((s) => s.status === "open" || s.status === "started");
  return (
    <Notice kind="done">
      <p>{t(course.status === "done" ? "learn.courseDone" : "step.done")}</p>
      <p className="mt-2 flex flex-wrap gap-3">
        {next && (
          <Link to={`/learn/${course.id}/${next.id}`} className="btn btn-primary">
            {t("learn.next")}
          </Link>
        )}
        <Link to={`/learn/${course.id}`} className="btn">
          {t("learn.toCourse")}
        </Link>
      </p>
    </Notice>
  );
}

function StepView({ courseId, stepId }: { courseId: string; stepId: string }) {
  const { t } = useI18n();
  const key = useLearnKeys();
  const course = useCourse(courseId);
  const path = { course_id: courseId, step_id: stepId };
  const content = useQuery({
    queryKey: key("step", courseId, stepId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/learn/courses/{course_id}/steps/{step_id}", { params: { path }, signal })),
  });
  const step = course.data?.content.find((s) => s.id === stepId);
  const error = content.error ?? course.error;
  return (
    <Page
      title={content.data?.title ?? t("nav.learn")}
      language={course.data?.language}
      actions={
        <Link to={`/learn/${courseId}`} className="btn">
          {t("learn.toCourse")}
        </Link>
      }
    >
      {error && (
        <ErrorNotice
          error={error}
          onRetry={() => {
            void content.refetch();
            void course.refetch();
          }}
        />
      )}
      {!error && (content.isPending || course.isPending) && <Loading />}
      {content.data && course.data && (
        <>
          <Body content={content.data} course={course.data} path={path} />
          <div aria-live="polite">{content.data.done && <Finished course={course.data} stepId={stepId} />}</div>
          <Guides links={step?.guides ?? []} />
        </>
      )}
    </Page>
  );
}

/** A new key for each step, so nothing typed or playing in one appears in the next. */
export function Component() {
  const { courseId = "", stepId = "" } = useParams();
  return <StepView key={stepId} courseId={courseId} stepId={stepId} />;
}
