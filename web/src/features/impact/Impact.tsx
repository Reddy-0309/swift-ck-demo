import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextField } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import { useChange } from "@/features/knowledge/data";
import { In, LanguageName } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { day, month } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Figure, useKpis, useOverview } from "./data";
import { Reports } from "./Reports";
import { Meaning, QuarterSelect } from "./parts";

function Overview() {
  const { t, language } = useI18n();
  const [params] = useSearchParams();
  const quarter = params.get("quarter");
  const query = useOverview(quarter);
  const o = query.data;
  return (
    <>
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {o && (
        <>
          <Panel>
            <QuarterSelect quarters={o.quarters} now={o.quarter} />
            <p>{t("impact.until", { day: day(o.until, language) })}</p>
            <Meaning of={o.definitions} parts={["period", "hidden"]} />
          </Panel>
          <Panel title={t("ready.courses")}>
            {o.courses.length === 0 ? (
              <Notice>{t("ready.none")}</Notice>
            ) : (
              <Table
                caption={t("ready.courses")}
                rows={o.courses}
                rowKey={(c) => c.id}
                columns={[
                  {
                    label: t("ready.course"),
                    cell: (c) => (
                      <Link to={`/impact/${c.id}?quarter=${o.quarter}`} className="inline-flex min-h-11 items-center font-semibold">
                        <In language={c.language}>{c.title}</In>
                      </Link>
                    ),
                  },
                  { label: t("impact.started"), cell: (c) => <Figure value={c.started} /> },
                  { label: t("impact.completed"), cell: (c) => <Figure value={c.completed} /> },
                  { label: t("impact.rating"), cell: (c) => (c.rating === null ? t("impact.nothing") : <Figure value={c.rating} suffix=" / 5" />) },
                  { label: t("impact.gain"), cell: (c) => (c.gain === null ? t("impact.nothing") : <Figure value={c.gain} sign />) },
                ]}
              />
            )}
            <Meaning of={o.definitions} parts={["started", "completed", "survey", "gain"]} />
          </Panel>
          <Panel title={t("impact.answers")}>
            <dl className="flex flex-wrap gap-x-10 gap-y-3">
              {(["answered", "unanswered"] as const).map((k) => (
                <div key={k}>
                  <dt className="text-muted">{t(`impact.${k}`)}</dt>
                  <dd className="text-2xl font-bold tabular-nums">{o[k]}</dd>
                </div>
              ))}
            </dl>
            <Meaning of={o.definitions} parts={["answers"]} />
          </Panel>
          <Panel title={t("impact.needs")}>
            {o.needs.length === 0 ? (
              <Notice>{t("needs.none")}</Notice>
            ) : (
              <Table
                caption={t("impact.needs")}
                rows={o.needs}
                rowKey={(n) => `${n.reason} ${n.about} ${n.language}`}
                columns={[
                  { label: t("needs.asked"), cell: (n) => (n.about ? <bdi className="wrap-anywhere">{n.about}</bdi> : t("impact.typed")) },
                  { label: t("needs.reason"), cell: (n) => named(t, "needs", n.reason) },
                  { label: t("people.language"), cell: (n) => <LanguageName code={n.language} /> },
                  { label: t("impact.times"), cell: (n) => <Figure value={n.times} /> },
                ]}
              />
            )}
            <Meaning of={o.definitions} parts={["needs"]} />
          </Panel>
        </>
      )}
    </>
  );
}

// ------------------------------------------------------------------ business figures

type Kpi = Schemas["KpiOut"];

function KpiForm({ kpi, onClose }: { kpi: Kpi | null; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const courses = useOverview(null).data?.courses ?? [];
  return (
    <Dialog title={kpi ? kpi.name : t("kpi.new")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const form = formValues(e.currentTarget);
          const text = (name: string) => form[name] ?? "";
          const body = { name: text("name"), unit: text("unit"), better: text("better") === "down" ? ("down" as const) : ("up" as const), course_id: text("course") || null };
          save.mutate(() =>
            kpi
              ? unwrap(client.PUT("/api/kpis/{kpi_id}", { params: { path: { kpi_id: kpi.id } }, body: { ...body, row_version: kpi.row_version } }))
              : unwrap(client.POST("/api/kpis", { body: { ...body, code: text("code") } })),
          );
        }}
      >
        <ErrorNotice error={save.error} />
        {!kpi && <TextField name="code" label={t("courses.code")} hint={t("kpi.codeHint")} required maxLength={64} />}
        <TextField name="name" label={t("kpi.name")} defaultValue={kpi?.name} required maxLength={200} />
        <TextField name="unit" label={t("kpi.unit")} hint={t("kpi.unitHint")} defaultValue={kpi?.unit} required maxLength={40} />
        <SelectField name="better" label={t("kpi.better")} defaultValue={kpi?.better ?? "down"}>
          <option value="down">{t("kpi.better.down")}</option>
          <option value="up">{t("kpi.better.up")}</option>
        </SelectField>
        <SelectField name="course" label={t("kpi.course")} hint={t("kpi.courseHint")} defaultValue={kpi?.course_id ?? ""}>
          <option value="">{t("kpi.noCourse")}</option>
          {courses.map((c) => (
            <option key={c.id} value={c.id} lang={c.language}>
              {c.title}
            </option>
          ))}
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function KpiImport() {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [file, setFile] = useState(0);
  const send = useChange<Schemas["KpiImported"]>((r) => {
    if (!r.applied) return;
    setText("");
    setFile((n) => n + 1);
  });
  const go = (dry_run: boolean) => send.mutate(() => unwrap(client.POST("/api/kpis/import", { body: { text, dry_run } })));
  const result = send.data;
  return (
    <Panel title={t("kpi.import")}>
      <p className="max-w-prose">{t("kpi.importHelp")}</p>
      <pre dir="ltr" className="rounded-md border border-line bg-paper p-3 whitespace-pre-wrap wrap-anywhere">
        {"code,month,value\nDAMAGE,2026-11,3.4"}
      </pre>
      <TextField
        key={file}
        type="file"
        accept=".csv,text/csv"
        label={t("studio.file")}
        onChange={(e) => {
          send.reset();
          setText("");
          void e.target.files?.[0]?.text().then(setText);
        }}
      />
      <ErrorNotice error={send.error} />
      {result && (
        <Notice kind={result.problems.length > 0 ? "error" : result.applied ? "done" : "info"}>
          <p>{t(result.applied ? "kpi.done" : "kpi.would", { rows: result.rows, changed: result.changed })}</p>
          {result.problems.length > 0 && (
            <ul>
              {result.problems.slice(0, 50).map((p, i) => (
                <li key={i}>
                  {t("import.row", { row: p.row, problem: named(t, "import", p.code) })} <bdi>{p.value}</bdi>
                </li>
              ))}
            </ul>
          )}
        </Notice>
      )}
      <div className="flex flex-wrap gap-3">
        <Button kind={result ? "plain" : "primary"} disabled={!text} busy={send.isPending} onClick={() => go(true)}>
          {t("import.check")}
        </Button>
        {result && !result.applied && result.problems.length === 0 && (
          <Button kind="primary" disabled={!text} busy={send.isPending} onClick={() => go(false)}>
            {t("import.apply")}
          </Button>
        )}
      </div>
    </Panel>
  );
}

function Kpis() {
  const { t, language } = useI18n();
  const { can } = useMe();
  const list = useKpis();
  const [open, setOpen] = useState<Kpi | "new" | null>(null);
  const may = can("report.export");
  return (
    <>
      {open && <KpiForm kpi={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <Panel title={t("kpi.title")}>
        <p className="max-w-prose">{t("kpi.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("kpi.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("kpi.title")}
            rows={list.data}
            rowKey={(k) => k.id}
            columns={[
              { label: t("kpi.name"), cell: (k) => <strong>{k.name}</strong> },
              { label: t("courses.code"), cell: (k) => <bdi>{k.code}</bdi> },
              {
                label: t("kpi.latest"),
                cell: (k) => {
                  const last = k.values.at(-1);
                  return last ? `${last.value} ${k.unit}, ${month(last.month, language)}` : t("impact.nothing");
                },
              },
              ...(may ? [{ label: t("impact.edit"), cell: (k: Kpi) => <Button aria-label={t("kpi.editName", { name: k.name })} onClick={() => setOpen(k)}>{t("impact.edit")}</Button> }] : []),
            ]}
          />
        )}
        {may && (
          <div>
            <Button kind="primary" onClick={() => setOpen("new")}>
              {t("kpi.new")}
            </Button>
          </div>
        )}
      </Panel>
      {may && list.data && list.data.length > 0 && <KpiImport />}
    </>
  );
}

export function Component() {
  const { t } = useI18n();
  const view = useView(["overview", "reports", "figures"]);
  return (
    <Page title={t("nav.impact")}>
      <Views label={t("nav.impact")} now={view} views={[["overview", "impact.overview"], ["reports", "reports.title"], ["figures", "kpi.title"]]} />
      {view === "overview" ? <Overview /> : view === "reports" ? <Reports /> : <Kpis />}
    </Page>
  );
}

