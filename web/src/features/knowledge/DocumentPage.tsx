import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useChange, useKeys } from "./data";
import { LanguageName, StateTag } from "./parts";
import { SourcePane } from "./SourcePane";

function ByHand({ sourceId, onClose }: { sourceId: string; onClose: () => void }) {
  const { t } = useI18n();
  const go = useNavigate();
  const create = useChange<{ id: string }>(({ id }) => void go(`/versions/${id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const title = formValues(e.currentTarget)["title"] ?? "";
    create.mutate(() => unwrap(client.POST("/api/guides", { body: { source_id: sourceId, title, risk: "MEDIUM" } })));
  };
  return (
    <Dialog title={t("docs.byHand")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={create.error} />
        <TextField name="title" label={t("docs.guideTitle")} maxLength={300} required />
        <div>
          <Button type="submit" kind="primary" busy={create.isPending}>
            {t("docs.byHand")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Runs({ runs }: { runs: Schemas["RunOut"][] }) {
  const { t } = useI18n();
  if (runs.length === 0) return null;
  return (
    <Panel title={t("docs.runs")}>
      <ul className="grid gap-3">
        {runs.map((r) => (
          <li key={r.id}>
            <p>
              <StateTag group="run.status" state={r.status} /> {dateTime(r.created_at, "en")}, {named(t, "engine", r.engine ?? r.requested_engine)}
              {r.model && <bdi> ({r.model})</bdi>}
            </p>
            {r.reason && <p>{named(t, "note", r.reason)}</p>}
            {r.warnings.length > 0 && (
              <ul className="ms-5 list-disc">
                {r.warnings.map((w, i) => (
                  <li key={i}>
                    {named(t, "note", w.kind)}
                    {w.text && <bdi className="text-muted"> ({w.text})</bdi>}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function Component() {
  const { sourceId = "" } = useParams();
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const [byHand, setByHand] = useState(false);
  const params = { path: { source_id: sourceId } };
  const detail = useQuery({
    queryKey: key("source", sourceId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/sources/{source_id}", { params, signal })),
    refetchInterval: (q) =>
      q.state.data && (q.state.data.source.status === "processing" || q.state.data.runs.some((r) => r.status === "queued")) ? 1500 : false,
  });
  const draft = useChange<unknown>();
  const download = useChange<{ url: string }>(({ url }) => location.assign(url));
  if (!detail.data) {
    return (
      <Page title={t("docs.title")}>
        {detail.error ? <ErrorNotice error={detail.error} onRetry={() => void detail.refetch()} /> : <Loading />}
      </Page>
    );
  }
  const { source, runs, model_available } = detail.data;
  const waiting = runs.some((r) => r.status === "queued");
  const start = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const engine = formValues(e.currentTarget)["engine"] === "model" ? "model" : "rules";
    draft.mutate(() => unwrap(client.POST("/api/sources/{source_id}/draft", { params, body: { engine } })));
  };
  return (
    <Page
      key={source.id}
      title={source.title}
      actions={
        <Button busy={download.isPending} onClick={() => download.mutate(() => unwrap(client.GET("/api/sources/{source_id}/file", { params })))}>
          {t("docs.download")}
        </Button>
      }
    >
      <ErrorNotice error={draft.error ?? download.error} />
      {source.superseded_by && (
        <Notice>
          {t("docs.replaced")} <Link to={`/documents/${source.superseded_by}`}>{t("docs.openNewer")}</Link>
        </Notice>
      )}
      <Panel>
        <p>
          <StateTag group="source.status" state={source.status} /> <bdi>{source.document_key}</bdi>, {t("docs.revision").toLowerCase()} {source.revision},{" "}
          <LanguageName code={source.language} />
        </p>
        {source.status === "failed" && <Notice kind="error">{t("docs.failed", { reason: (source.reason ?? "").replaceAll("_", " ") })}</Notice>}
        {source.findings.length > 0 && (
          <div>
            <h2>{t("docs.findings")}</h2>
            <ul className="ms-5 list-disc">
              {source.findings.map((f, i) => (
                <li key={i}>
                  {named(t, "finding", f.kind)}
                  {f.page != null && `, ${t("docs.findingPage", { page: f.page })}`}
                  {f.excerpt && (
                    <q lang={source.language} className="block text-muted">
                      {f.excerpt}
                    </q>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        {source.status === "ready" && !source.superseded_by && can("draft.edit") && (
          <form className="grid gap-3" onSubmit={start}>
            <p>{t("docs.draftHelp")}</p>
            {model_available && (
              <SelectField name="engine" label={t("docs.engine")}>
                <option value="rules">{t("engine.rules")}</option>
                <option value="model">{t("engine.model")}</option>
              </SelectField>
            )}
            <div className="flex flex-wrap gap-2">
              <Button type="submit" kind="primary" busy={draft.isPending || waiting}>
                {t("docs.draft")}
              </Button>
              <Button onClick={() => setByHand(true)}>{t("docs.byHand")}</Button>
            </div>
          </form>
        )}
        {runs.some((r) => r.status === "done") && (
          <p>
            <Link to="/guides">{t("docs.seeGuides")}</Link>
          </p>
        )}
      </Panel>
      <Runs runs={runs} />
      {source.status === "ready" && <SourcePane sourceId={source.id} label={t("docs.text")} language={source.language} span={null} />}
      {byHand && <ByHand sourceId={source.id} onClose={() => setByHand(false)} />}
    </Page>
  );
}
