import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag, TextArea } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime, day, dayIn } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { BuildFacts } from "./BuildPage";
import { BuildView, SignOffs } from "./BuildView";
import { Changes } from "./Changes";
import { ClientMeetings } from "./Meetings";
import { ClientMessages } from "./Messages";
import type { ClientBuild } from "./data";

function useClientProjects() {
  const key = useKeys();
  return useQuery({ queryKey: key("client-projects"), queryFn: ({ signal }) => unwrap(client.GET("/api/client/projects", { signal })) });
}

/** What waits for the client, and how each project stands. */
export function ReviewList() {
  const { t } = useI18n();
  const key = useKeys();
  const list = useQuery({ queryKey: key("client-builds"), queryFn: ({ signal }) => unwrap(client.GET("/api/client/builds", { signal })), staleTime: 0 });
  const projects = useClientProjects();
  return (
    <Page title={t("nav.clientReview")}>
      <Panel title={t("client.toReview")}>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("client.nothing")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("client.toReview")}
            rows={list.data}
            rowKey={(b) => b.build_id}
            columns={[
              {
                label: t("projects.deliverable"),
                cell: (b) => (
                  <>
                    <Link to={`/reviews/builds/${b.build_id}`} className="font-semibold">
                      {b.deliverable}
                    </Link>{" "}
                    <span className="text-muted">
                      {t("builds.number", { n: b.number })}, {named(t, "build", b.kind)}
                    </span>
                  </>
                ),
              },
              { label: t("projects.name"), cell: (b) => b.project },
              { label: t("projects.stage"), cell: (b) => b.stage },
              { label: t("client.shared"), cell: (b) => dateTime(b.shared_at, "en") },
              {
                label: t("projects.status"),
                cell: (b) => (
                  <span className="flex flex-wrap gap-2">
                    {b.waiting && <Tag kind="strong">{t("client.waiting")}</Tag>}
                    {b.decision && <Tag kind={b.decision === "approved" ? "good" : "bad"}>{named(t, "decision", `client_${b.decision}`)}</Tag>}
                    {b.open_comments > 0 && <Tag>{t("projects.comments", { n: b.open_comments })}</Tag>}
                  </span>
                ),
              },
            ]}
          />
        )}
      </Panel>
      <Panel title={t("nav.projects")}>
        {projects.error && <ErrorNotice error={projects.error} onRetry={() => void projects.refetch()} />}
        {projects.isPending && <Loading />}
        {projects.data?.length === 0 && <p>{t("client.noProjects")}</p>}
        <ul className="divide-y divide-line">
          {projects.data?.map((p) => (
            <li key={p.id} className="py-2">
              <Link to={`/reviews/projects/${p.id}`} className="font-semibold">
                {p.title}
              </Link>{" "}
              <bdi className="text-muted">{p.code}</bdi>
            </li>
          ))}
        </ul>
      </Panel>
    </Page>
  );
}

function Decide({ build }: { build: ClientBuild }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);
  const send = useChange<unknown>();
  const decide = (decision: "approved" | "changes") => {
    // The reason for changes is what the team works from.
    if (decision === "changes" && !note.trim()) {
      setMissing(true);
      return;
    }
    if (decision === "approved" && !confirm(t("client.approveSure", { n: build.number }))) return;
    send.mutate(() => unwrap(client.POST("/api/client/builds/{build_id}/decision", { params: { path: { build_id: build.id } }, body: { decision, note } })));
  };
  return (
    <Panel title={t("client.decide")}>
      <p className="max-w-prose">{t("client.decideHelp")}</p>
      <ErrorNotice error={send.error} />
      <TextArea
        label={t("client.note")}
        hint={t("client.noteHint")}
        value={note}
        maxLength={2000}
        error={missing ? t("client.noteMissing") : undefined}
        onChange={(e) => {
          setNote(e.target.value);
          setMissing(false);
        }}
      />
      <div className="flex flex-wrap gap-3">
        <Button kind="primary" busy={send.isPending} onClick={() => decide("approved")}>
          {t("client.approve")}
        </Button>
        <Button busy={send.isPending} onClick={() => decide("changes")}>
          {t("client.changes")}
        </Button>
      </div>
    </Panel>
  );
}

export function ReviewBuild() {
  const { t } = useI18n();
  const { can } = useMe();
  const { buildId = "" } = useParams();
  const key = useKeys();
  const found = useQuery({
    queryKey: key("client-build", buildId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/client/builds/{build_id}", { params: { path: { build_id: buildId } }, signal })),
    staleTime: 4 * 60_000, // the picture links work for a few minutes
  });
  const b = found.data;
  if (!b) {
    return (
      <Page title={t("nav.clientReview")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  return (
    <Page title={b.deliverable}>
      <p>
        <Link to="/reviews/builds">{t("nav.clientReview")}</Link>
      </p>
      <BuildFacts build={b} />
      {b.superseded && <Notice>{t("builds.superseded")}</Notice>}
      {b.note && <p className="max-w-prose whitespace-pre-line">{b.note}</p>}
      <SignOffs build={b} />
      <BuildView build={b} staff={false} may={can("review.comment")} />
      {b.may_sign && <Decide key={b.id} build={b} />}
    </Page>
  );
}

export function ReviewProject() {
  const { t } = useI18n();
  const { org } = useMe();
  const { projectId = "" } = useParams();
  const list = useClientProjects();
  const p = list.data?.find((x) => x.id === projectId);
  if (!p) {
    return (
      <Page title={t("nav.clientReview")}>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data && <Notice kind="error">{t("error.not_found")}</Notice>}
      </Page>
    );
  }
  return (
    <Page title={p.title}>
      <p className="flex flex-wrap gap-4">
        <Link to="/reviews/builds">{t("nav.clientReview")}</Link>
        <bdi className="font-semibold">{p.code}</bdi>
        <span>
          {t("projects.launch")} {p.launch_on ? day(p.launch_on, "en") : t("projects.noLaunch")}
        </span>
        {p.state !== "active" && <Tag kind="strong">{named(t, "projectState", p.state)}</Tag>}
      </p>
      <Panel title={t("client.progress")}>
        <ul className="grid gap-4">
          {p.deliverables.map((d) => (
            <li key={d.id} className="grid gap-1">
              <p className="font-semibold">{d.title}</p>
              <progress className="progress" aria-label={d.title} max={p.stages.length - 1} value={d.stage} />
              <p className="text-sm text-muted">
                {t("client.stageOf", { stage: p.stages[d.stage] ?? "", n: d.stage + 1, all: p.stages.length })}
                {!d.finished && `, ${t("projects.dueOn", { day: dayIn(d.due_at, org.timezone, "en") })}`}
              </p>
            </li>
          ))}
        </ul>
      </Panel>
      <ClientMessages projectId={p.id} />
      <ClientMeetings projectId={p.id} />
      <Changes projectId={p.id} deliverables={p.deliverables} side="client" />
    </Page>
  );
}
