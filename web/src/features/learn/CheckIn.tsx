import { useEffect, useRef } from "react";
import { Link, useLocation, useParams } from "react-router";
import { ErrorNotice, Loading, Notice, Page, Panel } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useLearnChange } from "./parts";

/** Opened by the phone's camera. The code is after the "#", so it is in no server's log. */
export function Component() {
  const { t } = useI18n();
  const { sessionId = "" } = useParams();
  const { hash } = useLocation();
  const code = hash.slice(1);
  const send = useLearnChange<unknown>();
  const sent = useRef("");
  const { mutate } = send;
  useEffect(() => {
    if (sent.current === code) return;
    sent.current = code;
    mutate(() => unwrap(client.POST("/api/learn/check-in", { body: { session_id: sessionId, code: code || "-" } })));
  }, [mutate, sessionId, code]);
  return (
    <Page title={t("checkin.title")}>
      <Panel>
        {send.isPending && <Loading />}
        <ErrorNotice error={send.error} />
        {send.isSuccess && <Notice kind="done">{t("checkin.done")}</Notice>}
        <p>
          <Link to="/learn" className="btn">
            {t("nav.learn")}
          </Link>
        </p>
      </Panel>
    </Page>
  );
}
