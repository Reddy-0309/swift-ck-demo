import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate } from "react-router";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag } from "@/design/ui";
import { useChange, useKeys, useSources } from "@/features/knowledge/data";
import { useProject, useProjects } from "@/features/projects/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

function DeliverableOf({ projectId }: { projectId: string }) {
  const { t } = useI18n();
  const project = useProject(projectId);
  if (project.error) return <ErrorNotice error={project.error} />;
  return (
    <SelectField name="deliverable" label={t("projects.deliverable")} required>
      <option value="">{t("intake.choose")}</option>
      {project.data?.deliverables.map((d) => (
        <option key={d.id} value={d.id}>
          {d.title}
        </option>
      ))}
    </SelectField>
  );
}

function Start({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const sources = useSources();
  const projects = useProjects();
  const [project, setProject] = useState("");
  const start = useChange<Schemas["Made"]>((made) => void navigate(`/workbench/${made.id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { source_id: v["source"] ?? "", deliverable_id: v["deliverable"] || null, engine: v["engine"] === "model" ? ("model" as const) : ("rules" as const) };
    if (!start.isPending) start.mutate(() => unwrap(client.POST("/api/conversions", { body })));
  };
  const ready = sources.data?.filter((s) => s.status === "ready" && !s.superseded_by);
  return (
    <Dialog title={t("bench.start")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={start.error ?? sources.error ?? projects.error} />
        {ready?.length === 0 && (
          <Notice>
            {t("bench.noSource")} <Link to="/documents">{t("docs.title")}</Link>
          </Notice>
        )}
        <SelectField name="source" label={t("bench.source")} required>
          <option value="">{t("intake.choose")}</option>
          {ready?.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </SelectField>
        <SelectField label={t("bench.project")} hint={t("bench.projectHint")} value={project} onChange={(e) => setProject(e.target.value)}>
          <option value="">{t("studio.none")}</option>
          {projects.data
            ?.filter((p) => p.state === "active")
            .map((p) => (
              <option key={p.id} value={p.id}>
                {p.title} ({p.code})
              </option>
            ))}
        </SelectField>
        {project && <DeliverableOf key={project} projectId={project} />}
        <SelectField name="engine" label={t("docs.engine")}>
          <option value="rules">{t("engine.rules")}</option>
          <option value="model">{t("engine.model")}</option>
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={start.isPending}>
            {t("bench.start")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const [adding, setAdding] = useState(false);
  const list = useQuery({
    queryKey: key("conversions"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/conversions", { signal })),
    refetchInterval: (q) => (q.state.data?.some((c) => c.status === "running" || c.status === "queued") ? 2000 : false),
  });
  return (
    <Page
      title={t("nav.workbench")}
      actions={
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("bench.start")}
        </Button>
      }
    >
      <Panel>
        <p className="max-w-prose">{t("bench.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("bench.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("nav.workbench")}
            rows={list.data}
            rowKey={(c) => c.id}
            columns={[
              {
                label: t("bench.source"),
                cell: (c) => (
                  <Link to={`/workbench/${c.id}`} className="font-semibold">
                    {c.title}
                  </Link>
                ),
              },
              { label: t("projects.status"), cell: (c) => <Tag kind={c.status === "failed" ? "bad" : c.status === "exported" ? "good" : "strong"}>{named(t, "conversion", c.status)}</Tag> },
              { label: t("bench.items"), cell: (c) => t("bench.undecided", { n: c.undecided, all: c.items }) },
              { label: t("studio.updated"), cell: (c) => dateTime(c.created_at, "en") },
            ]}
          />
        )}
      </Panel>
      {adding && <Start onClose={() => setAdding(false)} />}
    </Page>
  );
}
