import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { AppLink } from "./AppLink";
import { DefectFields, OUTCOMES, OutcomeTag, readDefect } from "./quality";
import { CaseWords } from "./QualityPage";

type Run = Schemas["TestRunOut"];
type Case = Run["cases"][number];

function ResultForm({ run, of }: { run: Run; of: Case }) {
  const { t } = useI18n();
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number] | "">(of.result?.outcome ?? "");
  const [defect, setDefect] = useState(of.result?.defect_id ?? "new");
  const save = useChange<unknown>();
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    if (!outcome || save.isPending) return;
    save.mutate(async () => {
      const note = formValues(form)["note"] ?? "";
      const failed = outcome === "failed";
      const body = {
        outcome, note: outcome === "passed" ? "" : note, defect_id: failed && defect !== "new" ? defect : null,
        defect: failed && defect === "new" ? await readDefect(form) : null,
      };
      return unwrap(client.PUT("/api/test-runs/{run_id}/results/{case_id}", { params: { path: { run_id: run.id, case_id: of.case_id } }, body }));
    });
  };
  return (
    <form className="grid max-w-prose gap-4" onSubmit={submit}>
      <ErrorNotice error={save.error} />
      <SelectField label={t("run.result", { n: of.number })} value={outcome} required onChange={(e) => setOutcome(OUTCOMES.find((o) => o === e.target.value) ?? "")}>
        <option value="">{t("intake.choose")}</option>
        {OUTCOMES.map((o) => (
          <option key={o} value={o}>
            {t(`outcome.${o}`)}
          </option>
        ))}
      </SelectField>
      {outcome && outcome !== "passed" && <TextArea name="note" label={t("run.note")} defaultValue={of.result?.note} required maxLength={2000} />}
      {outcome === "failed" && (
        <>
          <SelectField label={t("run.which")} value={defect} onChange={(e) => setDefect(e.target.value)}>
            <option value="new">{t("run.new")}</option>
            {run.known.map((d) => (
              <option key={d.id} value={d.id}>
                {d.code}: {d.title}
              </option>
            ))}
          </SelectField>
          {defect === "new" && <DefectFields />}
        </>
      )}
      {save.isPending && outcome === "failed" && <Notice>{t("studio.uploading")}</Notice>}
      <div>
        <Button type="submit" busy={save.isPending} aria-label={`${t("run.save")}: ${of.title}`}>
          {t("run.save")}
        </Button>
      </div>
    </form>
  );
}

export function Component() {
  const { t } = useI18n();
  const { runId = "" } = useParams();
  const key = useKeys();
  const params = { path: { run_id: runId } };
  const found = useQuery({ queryKey: key("test-run", runId), queryFn: ({ signal }) => unwrap(client.GET("/api/test-runs/{run_id}", { params, signal })) });
  const finish = useChange<unknown>();
  const r = found.data;
  if (!r) {
    return (
      <Page title={t("quality.title")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  const left = r.cases.filter((c) => !c.result).length;
  return (
    <Page title={t("run.title", { n: r.build })}>
      <p className="flex flex-wrap gap-x-4 gap-y-1">
        <Link to={`/projects/${r.project_id}/items/${r.deliverable_id}/tests`}>{t("quality.named", { name: r.deliverable })}</Link>
        <Link to={`/builds/${r.build_id}`}>{t("run.openBuild")}</Link>
      </p>
      <p>{t("run.about", { device: r.device, by: r.by ?? t("defect.somebody"), when: dateTime(r.started_at, "en") })}</p>
      {r.finished_at && <Notice kind="done">{t("run.finishedAt", { when: dateTime(r.finished_at, "en") })}</Notice>}
      {r.superseded && <Notice>{t("run.old")}</Notice>}
      {r.address && r.version && <AppLink address={r.address} version={r.version} />}
      <Panel title={t("quality.cases")}>
        {!r.finished_at && <p className="font-semibold">{t("run.left", { n: left })}</p>}
        <ol className="grid gap-3">
          {r.cases.map((c) => (
            <li key={c.case_id}>
              <details open={!r.finished_at && !c.result} className="rounded-lg border border-line p-4">
                <summary className="min-h-11 cursor-pointer py-2">
                  <strong>{t("quality.caseN", { n: c.number, title: c.title })}</strong>{" "}
                  {c.result ? <OutcomeTag of={c.result.outcome} /> : <Tag kind="strong">{t("quality.notTested")}</Tag>}
                </summary>
                <div className="grid gap-4">
                  <CaseWords of={c} />
                  {c.result?.note && <p className="max-w-prose whitespace-pre-line">{c.result.note}</p>}
                  {c.result?.defect_id && (
                    <p>
                      <Link to={`/defects/${c.result.defect_id}`}>
                        {t("quality.defect")} <bdi>{c.result.defect}</bdi>
                      </Link>
                    </p>
                  )}
                  {r.may_edit && <ResultForm key={c.result?.defect_id ?? ""} run={r} of={c} />}
                </div>
              </details>
            </li>
          ))}
        </ol>
      </Panel>
      {r.may_edit && (
        <Panel title={t("run.finish")}>
          <p>{t("run.finishHelp")}</p>
          <ErrorNotice error={finish.error} />
          <div>
            <Button
              kind="primary"
              busy={finish.isPending}
              disabled={left > 0}
              onClick={() => {
                if (confirm(t("run.finishSure"))) finish.mutate(() => unwrap(client.POST("/api/test-runs/{run_id}/finish", { params })));
              }}
            >
              {t("run.finish")}
            </Button>
          </div>
        </Panel>
      )}
    </Page>
  );
}
