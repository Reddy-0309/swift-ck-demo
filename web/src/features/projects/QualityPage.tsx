import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { OutcomeTag, ReportDefect, SEVERITIES, SeverityTag, StateTag } from "./quality";

type Quality = Schemas["QualityOut"];
type Case = Schemas["CaseOut"];

function Defects({ q, onReport }: { q: Quality; onReport: () => void }) {
  const { t } = useI18n();
  const [all, setAll] = useState(false);
  const closed = q.defects.filter((d) => d.state === "closed").length;
  // The ones that stop a release come first.
  const rows = q.defects.filter((d) => all || d.state !== "closed").sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity));
  return (
    <Panel title={t("quality.defects")}>
      <div className="flex flex-wrap gap-3">
        {q.newest?.ready && (
          <Button kind="primary" onClick={onReport}>
            {t("quality.report")}
          </Button>
        )}
        {closed > 0 && <Button onClick={() => setAll(!all)}>{all ? t("quality.hideClosed") : t("quality.showClosed", { n: closed })}</Button>}
      </div>
      {rows.length === 0 ? (
        <p>{t(q.defects.length ? "quality.noOpen" : "quality.noDefects")}</p>
      ) : (
        <Table
          caption={t("quality.defects")}
          rows={rows}
          rowKey={(d) => d.id}
          columns={[
            {
              label: t("quality.defect"),
              cell: (d) => (
                <span>
                  <Link to={`/defects/${d.id}`} className="font-semibold">
                    {d.title}
                  </Link>{" "}
                  <bdi className="text-sm text-muted">{d.code}</bdi>
                </span>
              ),
            },
            { label: t("defect.severity"), cell: (d) => <SeverityTag of={d.severity} /> },
            { label: t("projects.status"), cell: (d) => <StateTag of={d} /> },
            { label: t("quality.seen"), cell: (d) => d.seen_build },
          ]}
        />
      )}
    </Panel>
  );
}

function CaseDialog({ itemId, of, onClose }: { itemId: string; of: Case | null; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { title: v["title"] ?? "", steps: v["steps"] ?? "", expected: v["expected"] ?? "" };
    if (save.isPending) return;
    save.mutate(() =>
      of
        ? unwrap(client.PUT("/api/test-cases/{case_id}", { params: { path: { case_id: of.id } }, body: { ...body, row_version: of.row_version } }))
        : unwrap(client.POST("/api/deliverables/{deliverable_id}/test-cases", { params: { path: { deliverable_id: itemId } }, body })),
    );
  };
  return (
    <Dialog title={of ? t("quality.changeN", { n: of.number }) : t("quality.addCase")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        {of && <Notice>{t("quality.newWords")}</Notice>}
        <TextField name="title" label={t("quality.caseTitle")} defaultValue={of?.title} required maxLength={200} />
        <TextArea name="steps" label={t("quality.steps")} defaultValue={of?.steps} rows={5} required maxLength={4000} />
        <TextArea name="expected" label={t("quality.expected")} defaultValue={of?.expected} required maxLength={2000} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(of ? "app.save" : "quality.addCase")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Cases({ q }: { q: Quality }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<Case | "add" | null>(null);
  const retire = useChange<unknown>();
  const left = q.cases.filter((c) => !c.last).length;
  return (
    <Panel title={t("quality.cases")}>
      <p className="max-w-prose">{t("quality.casesHelp")}</p>
      <ErrorNotice error={retire.error} />
      {q.cases.length === 0 && <p>{t("quality.noCases")}</p>}
      {q.cases.length > 0 && q.newest && <p className="font-semibold">{left ? t("quality.left", { n: left, all: q.cases.length }) : t("quality.allTested")}</p>}
      <ul className="divide-y divide-line">
        {q.cases.map((c) => (
          <li key={c.id} className="grid gap-2 py-3 sm:grid-cols-[1fr_auto] sm:items-start sm:gap-4">
            <details>
              <summary className="min-h-11 cursor-pointer py-2">
                <strong>{t("quality.caseN", { n: c.number, title: c.title })}</strong> {c.last ? <OutcomeTag of={c.last.outcome} /> : <Tag>{t("quality.notTested")}</Tag>}
              </summary>
              <CaseWords of={c} />
            </details>
            {q.may_write && (
              <div className="flex flex-wrap gap-2">
                <Button aria-label={t("quality.changeN", { n: c.number })} onClick={() => setOpen(c)}>
                  {t("quality.change")}
                </Button>
                <Button
                  aria-label={t("quality.retireN", { n: c.number })}
                  onClick={() => {
                    if (confirm(t("quality.retireSure", { title: c.title }))) {
                      retire.mutate(() =>
                        unwrap(client.DELETE("/api/test-cases/{case_id}", { params: { path: { case_id: c.id }, query: { row_version: c.row_version } } })),
                      );
                    }
                  }}
                >
                  {t("quality.retire")}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {q.may_write && (
        <div>
          <Button onClick={() => setOpen("add")}>{t("quality.addCase")}</Button>
        </div>
      )}
      {open && <CaseDialog itemId={q.deliverable_id} of={open === "add" ? null : open} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

export function CaseWords({ of }: { of: { steps: string; expected: string } }) {
  const { t } = useI18n();
  return (
    <dl className="grid max-w-prose gap-3">
      <div>
        <dt className="text-sm font-semibold text-muted">{t("quality.steps")}</dt>
        <dd className="whitespace-pre-line">{of.steps}</dd>
      </div>
      <div>
        <dt className="text-sm font-semibold text-muted">{t("quality.expected")}</dt>
        <dd className="whitespace-pre-line">{of.expected}</dd>
      </div>
    </dl>
  );
}

function StartRun({ build, onClose }: { build: NonNullable<Quality["newest"]>; onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const start = useChange<Schemas["Made"]>((made) => void navigate(`/test-runs/${made.id}`));
  return (
    <Dialog title={t("quality.start")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
          e.preventDefault();
          const device = formValues(e.currentTarget)["device"] ?? "";
          if (!start.isPending) start.mutate(() => unwrap(client.POST("/api/builds/{build_id}/test-runs", { params: { path: { build_id: build.id } }, body: { device } })));
        }}
      >
        <ErrorNotice error={start.error} />
        <p>{t("quality.startHelp", { n: build.number })}</p>
        <TextField name="device" label={t("quality.device")} hint={t("quality.deviceHint")} required maxLength={200} />
        <div>
          <Button type="submit" kind="primary" busy={start.isPending}>
            {t("quality.start")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Runs({ q }: { q: Quality }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [starting, setStarting] = useState(false);
  const mine = q.runs.find((r) => r.mine && !r.finished_at && r.build === q.newest?.number);
  return (
    <Panel title={t("quality.runs")}>
      {can("qa.signoff") &&
        (mine ? (
          <p>
            <Link className="btn" to={`/test-runs/${mine.id}`}>
              {t("quality.continue")}
            </Link>
          </p>
        ) : q.run_blocked ? (
          <Notice>{named(t, "quality.blocked", q.run_blocked)}</Notice>
        ) : (
          <div>
            <Button kind="primary" onClick={() => setStarting(true)}>
              {t("quality.start")}
            </Button>
          </div>
        ))}
      {q.runs.length === 0 ? (
        <p>{t("quality.noRuns")}</p>
      ) : (
        <Table
          caption={t("quality.runs")}
          rows={q.runs}
          rowKey={(r) => r.id}
          columns={[
            { label: t("quality.run"), cell: (r) => <Link to={`/test-runs/${r.id}`}>{t("quality.runN", { n: r.build, device: r.device })}</Link> },
            { label: t("quality.by"), cell: (r) => r.by ?? t("defect.somebody") },
            { label: t("quality.result"), cell: (r) => t("quality.tally", { passed: r.passed, failed: r.failed, blocked: r.blocked }) },
            { label: t("projects.status"), cell: (r) => (r.finished_at ? dateTime(r.finished_at, "en") : <Tag kind="strong">{t("quality.running")}</Tag>) },
          ]}
        />
      )}
      {starting && q.newest && <StartRun build={q.newest} onClose={() => setStarting(false)} />}
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { itemId = "" } = useParams();
  const key = useKeys();
  const found = useQuery({
    queryKey: key("quality", itemId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/deliverables/{deliverable_id}/quality", { params: { path: { deliverable_id: itemId } }, signal })),
  });
  const [reporting, setReporting] = useState(false);
  const q = found.data;
  if (!q) {
    return (
      <Page title={t("quality.title")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  return (
    <Page title={t("quality.named", { name: q.deliverable })}>
      <p className="flex flex-wrap gap-x-4 gap-y-1">
        <Link to={`/projects/${q.project_id}`}>{q.project}</Link>
        <Link to={`/projects/${q.project_id}/items/${q.deliverable_id}`}>{q.deliverable}</Link>
        {q.newest && (
          <Link to={`/builds/${q.newest.id}`}>
            {t("quality.newest", { n: q.newest.number })}
            {q.newest.version && (
              <>
                , <bdi>{t("app.versionN", { version: q.newest.version })}</bdi>
              </>
            )}
          </Link>
        )}
      </p>
      {!q.newest && <Notice>{t("quality.noBuild")}</Notice>}
      <Defects q={q} onReport={() => setReporting(true)} />
      <Runs q={q} />
      <Cases q={q} />
      {reporting && q.newest && <ReportDefect buildId={q.newest.id} onClose={() => setReporting(false)} />}
    </Page>
  );
}
