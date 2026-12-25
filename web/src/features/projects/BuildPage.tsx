import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Tag } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { BuildView, SignOffs } from "./BuildView";
import type { ClientBuild } from "./data";
import { ReportDefect } from "./quality";

export function BuildFacts({ build }: { build: ClientBuild }) {
  const { t } = useI18n();
  return (
    <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-muted">
      <span>{t("builds.number", { n: build.number })}</span>
      <span>{named(t, "build", build.kind)}</span>
      <span>{t("builds.stage", { stage: build.stage })}</span>
      <span>
        {t("builds.fingerprint")} <bdi className="font-semibold">{build.fingerprint}</bdi>
      </span>
      {build.shared_at && <span>{t("builds.sharedAt", { when: dateTime(build.shared_at, "en") })}</span>}
    </p>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { buildId = "" } = useParams();
  const key = useKeys();
  const found = useQuery({
    queryKey: key("build", buildId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/builds/{build_id}", { params: { path: { build_id: buildId } }, signal })),
    refetchInterval: (q) => (q.state.data?.status === "processing" ? 2000 : false),
    staleTime: 4 * 60_000, // the picture links work for a few minutes
  });
  const share = useChange<unknown>();
  const [reporting, setReporting] = useState(false);
  const b = found.data;
  if (!b) {
    return (
      <Page title={t("builds.title")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  return (
    <Page
      title={b.deliverable}
      actions={
        <div className="flex flex-wrap gap-3">
          {can("review.moderate") && !b.shared_at && b.status === "ready" && (
            <Button
              kind="primary"
              busy={share.isPending}
              onClick={() => share.mutate(() => unwrap(client.POST("/api/builds/{build_id}/share", { params: { path: { build_id: b.id } } })))}
            >
              {t("builds.share")}
            </Button>
          )}
          {b.status === "ready" && <Button onClick={() => setReporting(true)}>{t("quality.report")}</Button>}
          <Link className="btn" to={`/projects/${b.project_id}/items/${b.deliverable_id}/tests`}>
            {t("quality.title")}
          </Link>
          <Link className="btn" to={`/builds/${b.id}/release`}>
            {t("release.title")}
          </Link>
        </div>
      }
    >
      <p>
        <Link to={`/projects/${b.project_id}/items/${b.deliverable_id}`}>{b.project}</Link>
      </p>
      <BuildFacts build={b} />
      <ErrorNotice error={share.error} />
      {b.superseded && <Notice>{t("builds.superseded")}</Notice>}
      {!b.shared_at && <Notice>{t("builds.notShared")}</Notice>}
      {b.status === "processing" && <Notice>{t("builds.processing")}</Notice>}
      {b.status === "failed" && <Notice kind="error">{t("builds.failed", { reason: named(t, "files", b.reason ?? "") })}</Notice>}
      <SignOffs build={b} />
      {(b.note || b.internal_note) && (
        <Panel>
          {b.note && <p className="whitespace-pre-line">{b.note}</p>}
          {b.internal_note && (
            <p className="whitespace-pre-line">
              <Tag kind="strong">{t("review.internal")}</Tag> {b.internal_note}
            </p>
          )}
        </Panel>
      )}
      {b.made_by.length > 0 && <p className="text-sm text-muted">{t("builds.madeBy", { names: b.made_by.join(", ") })}</p>}
      {b.status === "ready" && <BuildView build={b} staff may />}
      {reporting && <ReportDefect buildId={b.id} onClose={() => setReporting(false)} />}
    </Page>
  );
}
