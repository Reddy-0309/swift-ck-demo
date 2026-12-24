import { ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { LanguageName } from "@/features/knowledge/parts";
import type { Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useReadiness } from "./data";

type Status = Schemas["CourseReady"]["status"];
const KIND = { ready: "good", partial: "strong", gap: "bad" } as const;

function Status({ status }: { status: Status }) {
  const { t } = useI18n();
  return <Tag kind={KIND[status]}>{t(`ready.${status}`)}</Tag>;
}

/** Says why a course is not ready, in words that name what to mend. */
function Why({ course }: { course: Schemas["CourseReady"] }) {
  const { t } = useI18n();
  const reasons = [
    ...(course.published ? [] : [t("ready.unpublished")]),
    ...(course.guides.length ? [] : [t("ready.noGuides")]),
    ...course.guides.filter((g) => !g.live).map((g) => t("ready.guideOut", { name: g.title })),
    ...course.scenarios.filter((s) => s.paused).map((s) => t("ready.scenarioPaused", { name: s.title })),
  ];
  if (reasons.length === 0) return <>{t("ready.backed", { guides: course.guides.length, scenarios: course.scenarios.length })}</>;
  return (
    <ul className="grid gap-1">
      {reasons.map((r) => (
        <li key={r}>{r}</li>
      ))}
    </ul>
  );
}

/** Languages in which every guide of the course is approved. */
const everywhere = (course: Schemas["CourseReady"]) =>
  (course.guides[0]?.languages ?? []).filter((code) => course.guides.every((g) => g.languages.includes(code)));

export function Component() {
  const { t } = useI18n();
  const ready = useReadiness();
  return (
    <Page title={t("nav.readiness")}>
      <p className="max-w-prose">{t("ready.help")}</p>
      {ready.error && <ErrorNotice error={ready.error} onRetry={() => void ready.refetch()} />}
      {ready.isPending && <Loading />}
      {ready.data && ready.data.courses.length === 0 && <Notice>{t("ready.none")}</Notice>}
      {ready.data && ready.data.paths.length > 0 && (
        <Panel title={t("ready.paths")}>
          <Table
            caption={t("ready.paths")}
            rows={ready.data.paths}
            rowKey={(x) => x.id}
            columns={[
              { label: t("ready.path"), cell: (x) => <strong>{x.title}</strong> },
              { label: t("projects.status"), cell: (x) => <Status status={x.status} /> },
              { label: t("ready.courses"), cell: (x) => x.courses.length },
            ]}
          />
        </Panel>
      )}
      {ready.data && ready.data.courses.length > 0 && (
        <Panel title={t("ready.courses")}>
          <Table
            caption={t("ready.courses")}
            rows={ready.data.courses}
            rowKey={(x) => x.id}
            columns={[
              { label: t("ready.course"), cell: (x) => <strong>{x.title}</strong> },
              { label: t("projects.status"), cell: (x) => <Status status={x.status} /> },
              { label: t("ready.why"), cell: (x) => <Why course={x} /> },
              {
                label: t("ready.languages"),
                cell: (x) => everywhere(x).map((code, i) => (
                  <span key={code}>
                    {i > 0 && ", "}
                    <LanguageName code={code} />
                  </span>
                )),
              },
            ]}
          />
        </Panel>
      )}
      <Panel title={t("ready.meaning")}>
        <dl className="grid gap-3">
          {(["ready", "partial", "gap"] as const).map((s) => (
            <div key={s} className="grid gap-1 sm:grid-cols-[8rem_1fr]">
              <dt>
                <Status status={s} />
              </dt>
              <dd>{t(`ready.${s}Means`)}</dd>
            </div>
          ))}
        </dl>
      </Panel>
    </Page>
  );
}
