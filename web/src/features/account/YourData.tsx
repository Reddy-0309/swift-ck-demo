import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, Tag, TextArea } from "@/design/ui";
import { client, HOME, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { dateTime, day, dayIn } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Kind = Schemas["PrivacyAsk"]["kind"];

export function YourData() {
  const { t, language } = useI18n();
  const { me } = useMe();
  const queries = useQueryClient();
  const [asking, setAsking] = useState<"correction" | "erasure" | null>(null);
  const again = () => queries.invalidateQueries({ queryKey: ["my-privacy"] });
  const list = useQuery({
    queryKey: ["my-privacy"],
    queryFn: ({ signal }) => unwrap(client.GET("/api/me/privacy", { ...HOME, signal })),
    refetchInterval: (q) => (q.state.data?.some((r) => r.kind === "access" && r.state === "approved") ? 3000 : false),
  });
  const ask = useMutation({
    mutationFn: (body: { kind: Kind; note: string }) => unwrap(client.POST("/api/me/privacy", { body, ...HOME })),
    onSuccess: () => {
      setAsking(null);
      return again();
    },
  });
  const takeBack = useMutation({
    mutationFn: (id: string) => unwrap(client.DELETE("/api/me/privacy/{request_id}", { params: { path: { request_id: id } }, ...HOME })),
    onSuccess: again,
  });
  const download = useConfirmed(async (id: string) =>
    location.assign((await unwrap(client.POST("/api/me/privacy/{request_id}/link", { params: { path: { request_id: id } }, ...HOME }))).url),
  );
  const start = (kind: "correction" | "erasure") => {
    ask.reset();
    setAsking(kind);
  };
  return (
    <Panel title={t("mydata.title")}>
      <p>{t("mydata.help")}</p>
      <ErrorNotice error={(asking ? null : ask.error) ?? takeBack.error ?? download.error} />
      <div className="flex flex-wrap gap-2">
        <Button busy={ask.isPending} onClick={() => ask.mutate({ kind: "access", note: "" })}>
          {t("mydata.access")}
        </Button>
        <Button onClick={() => start("correction")}>{t("mydata.correction")}</Button>
        <Button onClick={() => start("erasure")}>{t("mydata.erasure")}</Button>
      </div>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data && list.data.length > 0 && (
        <ul className="divide-y divide-line">
          {list.data.map((r) => (
            <li key={r.id} className="grid gap-2 py-3">
              <p className="flex flex-wrap items-center gap-2">
                <strong>{named(t, "mydata", r.kind)}</strong>
                <Tag kind={r.state === "refused" ? "bad" : "plain"}>{named(t, "mydata.state", r.state)}</Tag>
              </p>
              <p className="text-sm text-muted">
                {t("mydata.answerBy", { day: dayIn(r.created_at, me.org.timezone, language), by: day(r.answer_by, language) })}
              </p>
              {r.reason && <p dir="auto" className="whitespace-pre-line">{r.reason}</p>}
              {r.expires_at && <p className="text-sm">{t("mydata.until", { when: dateTime(r.expires_at, language) })}</p>}
              <div className="flex flex-wrap gap-2 empty:hidden">
                {r.ready && (
                  <Button kind="primary" busy={download.isPending} onClick={() => download.mutate(r.id)}>
                    {t("mydata.download")}
                  </Button>
                )}
                {r.state === "open" && (
                  <Button busy={takeBack.isPending} onClick={() => takeBack.mutate(r.id)}>
                    {t("mydata.takeBack")}
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {download.dialog}
      {asking && (
        <Dialog title={t(`mydata.${asking}`)} onClose={() => setAsking(null)}>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              ask.mutate({ kind: asking, note: formValues(e.currentTarget).note ?? "" });
            }}
          >
            <ErrorNotice error={ask.error} />
            {asking === "erasure" ? <Notice kind="info">{t("mydata.erasureHelp")}</Notice> : <p>{t("mydata.correctionHelp")}</p>}
            <TextArea name="note" label={t("mydata.note")} rows={3} maxLength={2000} required={asking === "correction"} />
            <div>
              <Button type="submit" kind={asking === "erasure" ? "danger" : "primary"} busy={ask.isPending}>
                {t("mydata.send")}
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </Panel>
  );
}
