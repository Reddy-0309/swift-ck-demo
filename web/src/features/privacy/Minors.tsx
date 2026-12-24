import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { dayIn } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Minor = Schemas["MinorOut"];
type NoticeText = Schemas["NoticeOut"];
const METHODS = ["signed_form", "in_person", "video_call", "government_id"] as const;

function useNotices() {
  const key = useKeys();
  return useQuery({ queryKey: key("consent-notices"), queryFn: ({ signal }) => unwrap(client.GET("/api/privacy/notices", { signal })) });
}

function Give({ minor, notice, onClose }: { minor: Minor; notice: NoticeText; onClose: () => void }) {
  const { t } = useI18n();
  const [code, setCode] = useState<string | null | undefined>();
  const give = useChange<Schemas["CodeOut"]>((r) => setCode(r.one_time_code));
  if (give.isSuccess)
    return (
      <Dialog title={t("minors.open", { name: minor.name })} onClose={onClose}>
        {code ? (
          <>
            <p className="mb-3">{t("people.codeHelp")}</p>
            <p className="rounded-md border border-line bg-paper p-4 text-center text-2xl font-bold break-all tabular-nums">
              <bdi>{code}</bdi>
            </p>
          </>
        ) : (
          <p>{t("minors.opened")}</p>
        )}
      </Dialog>
    );
  return (
    <Dialog title={t("minors.giveTitle", { name: minor.name })} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const method = METHODS.find((m) => m === v.method) ?? "signed_form";
          give.mutate(() =>
            unwrap(
              client.POST("/api/privacy/minors/{user_id}/consent", {
                params: { path: { user_id: minor.user_id } },
                body: { version: notice.version, method, evidence: v.evidence ?? "" },
              }),
            ),
          );
        }}
      >
        <ErrorNotice error={give.error} />
        <p>{t("minors.shown", { version: notice.version })}</p>
        <blockquote lang={notice.language} dir="auto" className="border-s-4 border-line ps-3 whitespace-pre-line">
          {notice.text}
        </blockquote>
        <SelectField name="method" label={t("minors.method")}>
          {METHODS.map((m) => (
            <option key={m} value={m}>
              {t(`minors.method.${m}`)}
            </option>
          ))}
        </SelectField>
        <TextField name="evidence" label={t("minors.evidence")} hint={t("minors.evidenceHint")} minLength={2} maxLength={200} required />
        <div>
          <Button type="submit" kind="primary" busy={give.isPending}>
            {t("minors.give")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Words() {
  const { t, language } = useI18n();
  const { org } = useMe();
  const notices = useNotices();
  const save = useChange<unknown>();
  const now = notices.data?.[0];
  return (
    <Panel title={t("minors.notice")}>
      <p className="max-w-prose">{t("minors.noticeHelp")}</p>
      {notices.error && <ErrorNotice error={notices.error} onRetry={() => void notices.refetch()} />}
      {notices.isPending && <Loading />}
      {notices.data && (
        <form
          key={now?.version ?? 0}
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            save.mutate(() => unwrap(client.POST("/api/privacy/notices", { body: { language: v.language ?? "en", text: v.text ?? "" } })));
          }}
        >
          <ErrorNotice error={save.error} />
          {now && <p>{t("minors.version", { version: now.version, day: dayIn(now.created_at, org.timezone, language) })}</p>}
          <LanguageSelect name="language" label={t("people.language")} defaultValue={now?.language ?? org.default_language} />
          <TextArea name="text" label={t("minors.text")} defaultValue={now?.text ?? ""} dir="auto" rows={5} minLength={20} maxLength={20000} required />
          <div>
            <Button type="submit" busy={save.isPending}>
              {t("minors.publish")}
            </Button>
          </div>
        </form>
      )}
    </Panel>
  );
}

export function Minors() {
  const { t, language } = useI18n();
  const { org } = useMe();
  const key = useKeys();
  const list = useQuery({ queryKey: key("minors"), queryFn: ({ signal }) => unwrap(client.GET("/api/privacy/minors", { signal })) });
  const notices = useNotices();
  const [giving, setGiving] = useState<Minor | null>(null);
  const [ending, setEnding] = useState<Minor | null>(null);
  const end = useChange<unknown>(() => setEnding(null));
  const notice = notices.data?.[0];
  return (
    <>
      <Panel title={t("minors.title")}>
        <p className="max-w-prose">{t("minors.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {notices.data && !notice && <Notice kind="info">{t("minors.needNotice")}</Notice>}
        {list.data?.length === 0 && <Notice>{t("minors.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("minors.title")}
            rows={list.data}
            rowKey={(m) => m.user_id}
            columns={[
              { label: t("people.name"), cell: (m) => <bdi>{m.name}</bdi> },
              { label: t("people.status"), cell: (m) => named(t, "status", m.status) },
              {
                label: t("minors.consent"),
                cell: (m) =>
                  m.given_at && m.method ? (
                    t("minors.given", { day: dayIn(m.given_at, org.timezone, language), method: named(t, "minors.method", m.method), version: m.version ?? "" })
                  ) : (
                    <Tag kind="bad">{t("minors.missing")}</Tag>
                  ),
              },
              {
                label: t("privacy.next"),
                cell: (m) =>
                  m.given_at ? (
                    <Button aria-label={t("minors.withdrawTitle", { name: m.name })} onClick={() => setEnding(m)}>
                      {t("minors.withdraw")}
                    </Button>
                  ) : m.status === "deactivated" || !notice ? (
                    ""
                  ) : (
                    <Button aria-label={t("minors.giveTitle", { name: m.name })} onClick={() => setGiving(m)}>
                      {t("minors.give")}
                    </Button>
                  ),
              },
            ]}
          />
        )}
      </Panel>
      <Words />
      {giving && notice && <Give minor={giving} notice={notice} onClose={() => setGiving(null)} />}
      {ending && (
        <Dialog title={t("minors.withdrawTitle", { name: ending.name })} onClose={() => setEnding(null)}>
          <div className="grid gap-4">
            <p>{t("minors.withdrawMeans")}</p>
            <ErrorNotice error={end.error} />
            <div>
              <Button
                kind="danger"
                busy={end.isPending}
                onClick={() => end.mutate(() => unwrap(client.DELETE("/api/privacy/minors/{user_id}/consent", { params: { path: { user_id: ending.user_id } } })))}
              >
                {t("minors.withdraw")}
              </Button>
            </div>
          </div>
        </Dialog>
      )}
    </>
  );
}
