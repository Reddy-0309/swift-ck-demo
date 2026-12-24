import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Table, Tag, TextArea } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { day, dayIn } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { PersonPicker } from "./PersonPicker";

type Request = Schemas["PrivacyRequestOut"];
const KINDS = ["access", "correction", "erasure"] as const;

function Record({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const add = useChange<unknown>(onClose);
  return (
    <Dialog title={t("privacy.record")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const kind = KINDS.find((k) => k === v.kind) ?? "access";
          add.mutate(() =>
            unwrap(client.POST("/api/privacy/people/{user_id}/requests", { params: { path: { user_id: v.user_id ?? "" } }, body: { kind, note: v.note ?? "" } })),
          );
        }}
      >
        <p>{t("privacy.recordHelp")}</p>
        <ErrorNotice error={add.error} />
        <PersonPicker />
        <SelectField name="kind" label={t("privacy.kind")}>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {t(`privacy.kind.${k}`)}
            </option>
          ))}
        </SelectField>
        <TextArea name="note" label={t("privacy.note")} maxLength={2000} />
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("privacy.saveRequest")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Answer({ request, onClose }: { request: Request; onClose: () => void }) {
  const { t } = useI18n();
  const key = useChange<unknown>(onClose);
  const send = useConfirmed(
    (body: Schemas["PrivacyAnswer"]) =>
      unwrap(client.POST("/api/privacy/requests/{request_id}/answer", { params: { path: { request_id: request.id } }, body })),
    () => key.mutate(() => Promise.resolve()),
  );
  const erasure = request.kind === "erasure";
  return (
    <>
      <Dialog title={t("privacy.answerTitle", { name: request.name })} onClose={onClose}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            send.mutate({ agree: v.agree === "yes", reason: v.reason ?? "" });
          }}
        >
          {request.note && (
            <blockquote dir="auto" className="border-s-4 border-line ps-3 whitespace-pre-line">
              {request.note}
            </blockquote>
          )}
          <Notice kind="info">{t(erasure ? "privacy.eraseMeans" : "privacy.correctMeans")}</Notice>
          <ErrorNotice error={send.error} />
          <fieldset>
            <legend className="font-semibold">{t("privacy.decision")}</legend>
            {(["yes", "no"] as const).map((x) => (
              <label key={x} className="flex min-h-11 items-center gap-3">
                <input type="radio" name="agree" value={x} required className="size-5 accent-brand" />
                {t(x === "no" ? "privacy.refuse" : erasure ? "privacy.erase" : "privacy.corrected")}
              </label>
            ))}
          </fieldset>
          <TextArea name="reason" label={t("privacy.reason")} hint={t("privacy.reasonHint")} maxLength={2000} />
          <div>
            <Button type="submit" kind="primary" busy={send.isPending}>
              {t("privacy.sendAnswer")}
            </Button>
          </div>
        </form>
      </Dialog>
      {send.dialog}
    </>
  );
}

export function Requests() {
  const { t, language } = useI18n();
  const { org } = useMe();
  const key = useKeys();
  const [recording, setRecording] = useState(false);
  const [answering, setAnswering] = useState<Request | null>(null);
  const [today] = useState(() => new Date().toISOString().slice(0, 10));
  const list = useQuery({
    queryKey: key("privacy-requests"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/privacy/requests", { signal })),
    refetchInterval: (q) => (q.state.data?.some((r) => r.state === "approved") ? 4000 : false),
  });
  const download = useConfirmed(async (id: string) =>
    location.assign((await unwrap(client.POST("/api/privacy/requests/{request_id}/link", { params: { path: { request_id: id } } }))).url),
  );
  return (
    <Panel title={t("privacy.requests")}>
      <p className="max-w-prose">{t("privacy.requestsHelp")}</p>
      <div>
        <Button kind="primary" onClick={() => setRecording(true)}>
          {t("privacy.record")}
        </Button>
      </div>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      <ErrorNotice error={download.error} />
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("privacy.noRequests")}</Notice>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("privacy.requests")}
          rows={list.data}
          rowKey={(r) => r.id}
          columns={[
            { label: t("people.name"), cell: (r) => (r.name ? <bdi>{r.name}</bdi> : t("privacy.erased")) },
            { label: t("privacy.kind"), cell: (r) => named(t, "privacy.kind", r.kind) },
            { label: t("privacy.received"), cell: (r) => dayIn(r.created_at, org.timezone, language) },
            {
              label: t("privacy.answerBy"),
              cell: (r) =>
                r.finished_at ? dayIn(r.finished_at, org.timezone, language) : (
                  <>
                    {day(r.answer_by, language)} {r.answer_by < today && <Tag kind="bad">{t("privacy.late")}</Tag>}
                  </>
                ),
            },
            { label: t("people.status"), cell: (r) => <Tag kind={r.state === "refused" ? "bad" : "plain"}>{named(t, "privacy.state", r.state)}</Tag> },
            {
              label: t("privacy.next"),
              cell: (r) =>
                r.may_decide ? (
                  <Button aria-label={t("privacy.answerTitle", { name: r.name })} onClick={() => setAnswering(r)}>
                    {t("privacy.answer")}
                  </Button>
                ) : r.may_download ? (
                  <Button busy={download.isPending} aria-label={t("privacy.downloadName", { name: r.name })} onClick={() => download.mutate(r.id)}>
                    {t("privacy.download")}
                  </Button>
                ) : r.state === "open" ? (
                  t("privacy.another")
                ) : (
                  ""
                ),
            },
          ]}
        />
      )}
      {download.dialog}
      {recording && <Record onClose={() => setRecording(false)} />}
      {answering && <Answer request={answering} onClose={() => setAnswering(null)} />}
    </Panel>
  );
}
