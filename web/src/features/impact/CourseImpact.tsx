import { Link, useParams, useSearchParams } from "react-router";
import { ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { direction, useI18n } from "@/lib/i18n";
import { Figure, quarterName, useOverview, useReport, type Report } from "./data";
import { Meaning, QuarterSelect } from "./parts";
import { Trend } from "./Trend";

function Numbers({ items }: { items: [string, number | null, string?][] }) {
  return (
    <dl className="flex flex-wrap gap-x-10 gap-y-3">
      {items.map(([label, value, suffix]) => (
        <div key={label}>
          <dt className="text-muted">{label}</dt>
          <dd className="text-2xl font-bold">
            <Figure value={value} suffix={suffix ?? ""} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Reaction({ r }: { r: Report }) {
  const { t } = useI18n();
  return (
    <Panel title={t("impact.l1")}>
      {r.survey.length === 0 && <Notice>{t("impact.noSurvey")}</Notice>}
      {r.survey.map((q) => (
        <section key={q.key} className="grid gap-2">
          <h3 className="text-lg font-bold">
            <In language={r.language}>{q.text}</In>
          </h3>
          <p className="flex flex-wrap gap-x-6 gap-y-1">
            <span>
              {t("impact.given")}: <Figure value={q.answers} />
            </span>
            {q.mean !== null && (
              <span>
                {t("impact.mean")}: <strong><Figure value={q.mean} suffix=" / 5" /></strong>
              </span>
            )}
          </p>
          {q.mean !== null && (
            <Table
              caption={q.text}
              rows={q.spread.map((n, i) => ({ stars: i + 1, n }))}
              rowKey={(x) => x.stars}
              columns={[
                { label: t("impact.stars"), cell: (x) => <bdi>{x.stars}</bdi> },
                { label: t("impact.given"), cell: (x) => <Figure value={x.n} /> },
              ]}
            />
          )}
          {q.comments.length > 0 && (
            <ul className="grid gap-1 border-s-4 border-line ps-3" lang={r.language} dir={direction(r.language)}>
              {q.comments.map((c, i) => (
                <li key={i} className="wrap-anywhere">{c}</li>
              ))}
            </ul>
          )}
        </section>
      ))}
      <Meaning of={r.definitions} parts={["survey"]} />
    </Panel>
  );
}

function Learning({ r }: { r: Report }) {
  const { t } = useI18n();
  return (
    <Panel title={t("impact.l2")}>
      <h3 className="text-lg font-bold">{t("impact.gainTitle")}</h3>
      {r.gain.people === 0 ? (
        <Notice>{t("impact.noGain")}</Notice>
      ) : (
        <Numbers items={[[t("impact.people"), r.gain.people], [t("impact.before"), r.gain.before, "%"], [t("impact.after"), r.gain.after, "%"]]} />
      )}
      <Meaning of={r.definitions} parts={["gain"]} />
      <h3 className="text-lg font-bold">{t("impact.items")}</h3>
      {r.items.length === 0 ? (
        <Notice>{t("impact.noItems")}</Notice>
      ) : (
        <Table
          caption={t("impact.items")}
          rows={r.items.map((x, i) => ({ ...x, i }))}
          rowKey={(x) => x.i}
          columns={[
            {
              label: t("impact.question"),
              cell: (x) => (
                <>
                  <In language={r.language}>{x.prompt}</In>
                  <span className="block text-sm text-muted">
                    <In language={r.language}>{x.step}</In> {t("scenarios.versionN", { n: x.version })}
                  </span>
                </>
              ),
            },
            { label: t("impact.given"), cell: (x) => <Figure value={x.answers} /> },
            { label: t("impact.right"), cell: (x) => <Figure value={x.right} suffix="%" /> },
            { label: t("impact.separates"), cell: (x) => (x.separates === null ? t("impact.nothing") : <Figure value={x.separates} />) },
            { label: t("impact.check"), cell: (x) => (x.signs.length === 0 ? t("impact.fine") : <span className="flex flex-wrap gap-2">{x.signs.map((s) => <Tag key={s} kind="strong">{t(`impact.sign.${s}`)}</Tag>)}</span>) },
          ]}
        />
      )}
      <Meaning of={r.definitions} parts={["items"]} />
    </Panel>
  );
}

function Behaviour({ r }: { r: Report }) {
  const { t } = useI18n();
  return (
    <Panel title={t("impact.l3")}>
      <Notice>{t("impact.honest")}</Notice>
      <h3 className="text-lg font-bold">{t("impact.observed")}</h3>
      {r.observed.length === 0 && <Notice>{t("impact.noObserved")}</Notice>}
      {r.observed.map((list) => (
        <div key={list.title} className="grid gap-2">
          <h4 className="font-semibold">
            <In language={list.language}>{list.title}</In>
          </h4>
          <Table
            caption={list.title}
            rows={list.items}
            rowKey={(x) => x.text}
            columns={[
              { label: t("impact.lookedFor"), cell: (x) => <In language={list.language}>{x.text}</In> },
              { label: t("impact.peopleBefore"), cell: (x) => <Figure value={x.people_before} /> },
              { label: t("impact.didBefore"), cell: (x) => (x.people_before === 0 ? t("impact.nothing") : <Figure value={x.before} suffix="%" />) },
              { label: t("impact.peopleAfter"), cell: (x) => <Figure value={x.people_after} /> },
              { label: t("impact.didAfter"), cell: (x) => (x.people_after === 0 ? t("impact.nothing") : <Figure value={x.after} suffix="%" />) },
            ]}
          />
        </div>
      ))}
      <Meaning of={r.definitions} parts={["observed"]} />
      <h3 className="text-lg font-bold">{t("impact.transfer")}</h3>
      {r.transfer.guides === 0 ? (
        <Notice>{t("ready.noGuides")}</Notice>
      ) : (
        <Numbers items={[[t("impact.people"), r.transfer.people], [t("impact.usedBefore"), r.transfer.used_before], [t("impact.usedAfter"), r.transfer.used_after]]} />
      )}
      <Meaning of={r.definitions} parts={["transfer"]} />
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { courseId = "" } = useParams();
  const [params] = useSearchParams();
  const quarter = params.get("quarter");
  const query = useReport(courseId, quarter);
  const quarters = useOverview(quarter).data?.quarters;
  const r = query.data;
  return (
    <Page
      title={r?.title ?? t("nav.impact")}
      language={r?.language}
      actions={
        <Link to={`/impact${quarter ? `?quarter=${quarter}` : ""}`} className="btn">
          {t("impact.back")}
        </Link>
      }
    >
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {r && (
        <>
          <Panel title={quarterName(r.quarter, t)}>
            {quarters && <QuarterSelect quarters={quarters} now={r.quarter} />}
            <Numbers items={[[t("impact.started"), r.started], [t("impact.completed"), r.completed]]} />
            {r.departments.length > 0 && (
              <Table
                caption={t("impact.departments")}
                rows={r.departments}
                rowKey={(d) => d.name ?? ""}
                columns={[
                  { label: t("impact.department"), cell: (d) => d.name ?? t("impact.noDepartment") },
                  { label: t("impact.completed"), cell: (d) => <Figure value={d.people} /> },
                ]}
              />
            )}
            <Meaning of={r.definitions} parts={["period", "hidden", "started", "completed", "departments"]} />
          </Panel>
          <Reaction r={r} />
          <Learning r={r} />
          <Behaviour r={r} />
          <Panel title={t("impact.l4")}>
            {r.kpis.length === 0 && <Notice>{t("impact.noKpis")}</Notice>}
            {r.kpis.map((k) => (
              <Trend key={k.name} kpi={k} />
            ))}
            <Meaning of={r.definitions} parts={["kpis"]} />
          </Panel>
        </>
      )}
    </Page>
  );
}
