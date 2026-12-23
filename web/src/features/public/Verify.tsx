import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { ErrorNotice, Loading, Notice, Panel } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { CertificateState } from "@/features/learn/certificates";
import { ApiError, client, unwrap } from "@/lib/api";
import { day } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { PublicFrame } from "./Frame";

/** Behind the code on a certificate. Shows only what is needed to compare it with the paper. */
export function Component() {
  const { t, language } = useI18n();
  const { code = "" } = useParams();
  const query = useQuery({
    queryKey: ["verify", code],
    staleTime: 0,
    queryFn: ({ signal }) => unwrap(client.GET("/api/verify/{code}", { params: { path: { code } }, signal })),
  });
  const c = query.data;
  const unknown = query.error instanceof ApiError && [404, 422].includes(query.error.status);
  return (
    <PublicFrame title={t("verify.title")} owner={c?.organisation}>
      {query.isPending && <Loading />}
      {unknown && <Notice kind="error">{t("verify.none")}</Notice>}
      {query.error && !unknown && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {c && (
        <Panel>
          <CertificateState state={c.state} large />
          <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[10rem_1fr] sm:gap-y-2">
            <dt className="text-muted">{t("verify.holder")}</dt>
            <dd className="font-semibold">
              <bdi>{c.holder}</bdi>
            </dd>
            <dt className="text-muted">{t("verify.course")}</dt>
            <dd className="font-semibold">
              <In language={c.language}>{c.title}</In>
            </dd>
            <dt className="text-muted">{t("cert.number")}</dt>
            <dd>
              <bdi>{c.label}</bdi>
            </dd>
            <dt className="text-muted">{t("cert.issued")}</dt>
            <dd>{day(c.issued_on, language)}</dd>
            {c.expires_on && (
              <>
                <dt className="text-muted">{t("cert.until")}</dt>
                <dd>{day(c.expires_on, language)}</dd>
              </>
            )}
            <dt className="text-muted">{t("cert.by")}</dt>
            <dd>
              <bdi>{c.organisation}</bdi>
            </dd>
          </dl>
          <p>{t("verify.compare")}</p>
        </Panel>
      )}
    </PublicFrame>
  );
}
