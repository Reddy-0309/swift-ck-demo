import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { QrCode } from "@/design/QrCode";
import { ErrorNotice, Loading, Page, Panel } from "@/design/ui";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** For the projector in the room. A new code comes just after the old one ends. */
export function Component() {
  const { t } = useI18n();
  const { sessionId = "" } = useParams();
  const key = useKeys();
  const code = useQuery({
    queryKey: key("session-code", sessionId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/sessions/{session_id}/code", { params: { path: { session_id: sessionId } }, signal })),
    gcTime: 0,
    // Also while the window is behind the slides.
    refetchIntervalInBackground: true,
    refetchInterval: (q) => (q.state.data ? q.state.data.seconds_left * 1000 + 200 : 15_000),
  });
  return (
    <Page
      title={t("training.codeTitle")}
      actions={
        <Link to={`/sessions/${sessionId}`} className="btn">
          {t("training.toSession")}
        </Link>
      }
    >
      <Panel>
        {code.error && (
          <>
            <ErrorNotice error={code.error} onRetry={() => void code.refetch()} />
            <p>{t("training.codeClosed")}</p>
          </>
        )}
        {code.isPending && <Loading />}
        {code.data && !code.error && (
          <div className="grid justify-items-center gap-4 text-center">
            <QrCode text={code.data.url} label={t("training.codeTitle")} className="aspect-square h-auto w-full max-w-[min(34rem,65dvh)]" />
            <p className="max-w-prose text-lg">{t("training.codeHelp")}</p>
          </div>
        )}
      </Panel>
    </Page>
  );
}
