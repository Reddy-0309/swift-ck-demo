import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime, day } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useBriefs, useProjects } from "./data";

function Unfinished() {
  const { t } = useI18n();
  const briefs = useBriefs(true);
  const drop = useChange<unknown>();
  if (briefs.error) return <ErrorNotice error={briefs.error} onRetry={() => void briefs.refetch()} />;
  if (!briefs.data?.length) return null;
  return (
    <Panel title={t("projects.unfinished")}>
      <ErrorNotice error={drop.error} />
      <ul className="divide-y divide-line">
        {briefs.data.map((b) => {
          const name = b.answers.title || t("intake.untitled");
          return (
            <li key={b.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
              <span>
                <Link to={`/projects/new/${b.id}`} className="font-semibold">
                  {name}
                </Link>
                <span className="block text-sm text-muted">{t("projects.savedBy", { by: b.by, when: dateTime(b.updated_at, "en") })}</span>
              </span>
              <Button
                aria-label={t("projects.dropNamed", { name })}
                onClick={() => {
                  if (confirm(t("projects.dropSure", { name }))) {
                    drop.mutate(() => unwrap(client.DELETE("/api/briefs/{brief_id}", { params: { path: { brief_id: b.id } } })));
                  }
                }}
              >
                {t("projects.drop")}
              </Button>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const navigate = useNavigate();
  const list = useProjects();
  const [closed, setClosed] = useState(false);
  const manage = can("project.manage");
  const start = useChange<Schemas["Made"]>((made) => void navigate(`/projects/new/${made.id}`));
  const shown = list.data?.filter((p) => closed || p.state !== "closed") ?? [];
  const hidden = (list.data?.length ?? 0) - shown.length;
  return (
    <Page
      title={t("nav.projects")}
      actions={
        manage && (
          <Button kind="primary" busy={start.isPending} onClick={() => start.mutate(() => unwrap(client.POST("/api/briefs")))}>
            {t("projects.new")}
          </Button>
        )
      }
    >
      <ErrorNotice error={start.error} />
      {manage && <Unfinished />}
      <Panel title={t("projects.running")}>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data && shown.length === 0 && <Notice>{t("projects.none")}</Notice>}
        {shown.length > 0 && (
          <Table
            caption={t("projects.running")}
            rows={shown}
            rowKey={(p) => p.id}
            columns={[
              {
                label: t("projects.name"),
                cell: (p) => (
                  <>
                    <Link to={`/projects/${p.id}`} className="font-semibold">
                      {p.title}
                    </Link>{" "}
                    <bdi className="text-muted">{p.code}</bdi>
                  </>
                ),
              },
              { label: t("intake.format"), cell: (p) => named(t, "format", p.format) },
              { label: t("projects.manager"), cell: (p) => p.manager ?? t("studio.none") },
              { label: t("projects.finished"), cell: (p) => t("projects.of", { n: p.finished, all: p.deliverables }) },
              {
                label: t("projects.dates"),
                cell: (p) => (
                  <span className="flex flex-wrap gap-2">
                    {p.launch_on ? day(p.launch_on, "en") : t("projects.noLaunch")}
                    {p.overdue > 0 && <Tag kind="bad">{t("projects.overdueN", { n: p.overdue })}</Tag>}
                    {p.state !== "active" && <Tag kind="strong">{named(t, "projectState", p.state)}</Tag>}
                  </span>
                ),
              },
            ]}
          />
        )}
        {(hidden > 0 || closed) && (
          <div>
            <Button aria-pressed={closed} onClick={() => setClosed(!closed)}>
              {closed ? t("projects.hideClosed") : t("projects.showClosed", { n: hidden })}
            </Button>
          </div>
        )}
      </Panel>
    </Page>
  );
}
