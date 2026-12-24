import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag } from "@/design/ui";
import { OutcomesPanel } from "@/features/awards/Outcomes";
import { Measuring } from "@/features/impact/Setup";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { TRACKS } from "./Courses";
import { useCourses, useGroups, useStaffCourse } from "./data";
import { Picker } from "./parts";
import { VersionEditor, type Version } from "./VersionEditor";

type Course = Schemas["CourseOut"];
const VISIBILITY = ["private", "cohort", "catalogue"] as const;

function Settings({ course }: { course: Course }) {
  const { t } = useI18n();
  const courses = useCourses();
  const groups = useGroups();
  const [track, setTrack] = useState(course.track);
  const [visibility, setVisibility] = useState(course.visibility);
  const [requires, setRequires] = useState(course.requires);
  const [cohorts, setCohorts] = useState(course.group_ids);
  const save = useChange<Course>();
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = { track, visibility, requires, group_ids: cohorts, row_version: course.row_version };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/courses/{course_id}", { params: { path: { course_id: course.id } }, body })));
  };
  return (
    <Panel title={t("courses.settings")}>
      <form className="grid gap-4" onSubmit={submit}>
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label={t("courses.track")} value={track} onChange={(e) => setTrack(TRACKS.find((x) => x === e.target.value) ?? track)}>
            {TRACKS.map((x) => (
              <option key={x} value={x}>
                {t(`track.${x}`)}
              </option>
            ))}
          </SelectField>
          <SelectField label={t("courses.visibility")} value={visibility} onChange={(e) => setVisibility(VISIBILITY.find((x) => x === e.target.value) ?? visibility)}>
            {VISIBILITY.map((x) => (
              <option key={x} value={x}>
                {t(`visibility.${x}`)}
              </option>
            ))}
          </SelectField>
        </div>
        {visibility === "cohort" && (
          <Picker label={t("courses.cohorts")} options={(groups.data ?? []).map((g) => ({ id: g.id, name: g.name }))} chosen={cohorts} onChange={setCohorts} />
        )}
        <Picker
          label={t("courses.requires")}
          options={(courses.data ?? []).filter((c) => c.id !== course.id && !c.archived).map((c) => ({ id: c.id, name: c.title, note: c.code }))}
          chosen={requires}
          onChange={setRequires}
        />
        <ErrorNotice error={save.error} />
        {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
        <div>
          <Button type="submit" busy={save.isPending}>
            {t("courses.saveSettings")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function Problems({ version }: { version: Version }) {
  const { t } = useI18n();
  if (version.problems.length === 0) return null;
  return (
    <Notice kind="error">
      <p>{t(version.state === "draft" ? "courses.fixFirst" : "courses.liveProblems")}</p>
      <ul className="ms-5 list-disc">
        {version.problems.map((p, i) => {
          const step = version.steps.find((s) => s.key === p.step);
          return (
            <li key={i}>
              {step && <span lang={version.language}>{step.title}: </span>}
              {named(t, "problem", p.code)}
            </li>
          );
        })}
      </ul>
    </Notice>
  );
}

function Live({ version }: { version: Version }) {
  const { t, language } = useI18n();
  return (
    <Panel title={t("courses.liveTitle", { n: version.number })}>
      {version.published_at && <p className="text-muted">{t("courses.publishedAt", { at: dateTime(version.published_at, language) })}</p>}
      <Problems version={version} />
      <ol className="ms-6 list-decimal">
        {version.steps.map((s) => (
          <li key={s.id} className="py-1">
            <span lang={version.language}>{s.title}</span> <span className="text-muted">{t(`kind.${s.body.kind}`)}</span>{" "}
            {!s.required && <Tag>{t("learn.optional")}</Tag>}
          </li>
        ))}
      </ol>
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { courseId = "" } = useParams();
  const query = useStaffCourse(courseId);
  const course = query.data;
  const [dirty, setDirty] = useState(false);
  const change = useChange<unknown>();
  const path = { course_id: courseId };
  const main = course?.published ?? course?.draft;
  const draft = course?.draft;
  return (
    <Page
      title={main?.title ?? t("nav.courses")}
      language={main?.language}
      actions={
        <div className="flex flex-wrap gap-3">
          {can("enrolment.manage") && course?.published && (
            <Link to={`/courses/${courseId}/people`} className="btn">
              {t("courses.people")}
            </Link>
          )}
          <Link to="/courses" className="btn">
            {t("courses.back")}
          </Link>
        </div>
      }
    >
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      <ErrorNotice error={change.error} />
      {course?.archived && <Notice>{t("courses.isArchived")}</Notice>}
      {course && !course.archived && (
        <>
          {draft && (
            <>
              <VersionEditor key={draft.id} version={draft} onDirty={setDirty} />
              <Panel title={t("courses.publishTitle")}>
                <p className="max-w-prose">{t("courses.publishHelp")}</p>
                <Problems version={draft} />
                {dirty && <Notice>{t("courses.saveFirst")}</Notice>}
                <div className="flex flex-wrap gap-3">
                  <Button
                    kind="primary"
                    disabled={dirty || draft.problems.length > 0}
                    busy={change.isPending}
                    onClick={() =>
                      change.mutate(() =>
                        unwrap(client.POST("/api/course-versions/{version_id}/publish", { params: { path: { version_id: draft.id } }, body: { row_version: draft.row_version } })),
                      )
                    }
                  >
                    {t("courses.publish")}
                  </Button>
                  {course.published && (
                    <Button
                      busy={change.isPending}
                      onClick={() => {
                        if (confirm(t("courses.discardSure"))) change.mutate(() => unwrap(client.DELETE("/api/course-versions/{version_id}", { params: { path: { version_id: draft.id } } })));
                      }}
                    >
                      {t("courses.discard")}
                    </Button>
                  )}
                </div>
              </Panel>
            </>
          )}
          {course.published && <Live version={course.published} />}
          {course.published && !draft && (
            <div>
              <Button kind="primary" busy={change.isPending} onClick={() => change.mutate(() => unwrap(client.POST("/api/courses/{course_id}/draft", { params: { path } })))}>
                {t("courses.newVersion")}
              </Button>
            </div>
          )}
          <Measuring courseId={course.id} language={main?.language ?? "en"} />
          <OutcomesPanel courseId={course.id} />
          <Settings key={course.row_version} course={course} />
          <Panel title={t("courses.archive")}>
            <p className="max-w-prose">{t("courses.archiveHelp")}</p>
            <div>
              <Button
                kind="danger"
                busy={change.isPending}
                onClick={() => {
                  if (confirm(t("courses.archiveSure"))) change.mutate(() => unwrap(client.POST("/api/courses/{course_id}/archive", { params: { path } })));
                }}
              >
                {t("courses.archive")}
              </Button>
            </div>
          </Panel>
        </>
      )}
    </Page>
  );
}
