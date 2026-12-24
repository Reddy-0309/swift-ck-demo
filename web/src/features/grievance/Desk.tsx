import { useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useParams } from "react-router";
import { Button, Check, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { LANGUAGES, useI18n, isLanguage } from "@/lib/i18n";

type Row = Schemas["GrievanceRow"];

/** One deadline: kept, missed, or how long is left. In words, so colour is never needed. */
function Deadline({ by, done, missed }: { by: string; done: string | null; missed: string | null }) {
  const { t, language } = useI18n();
  const [now] = useState(() => Date.now());
  const hours = Math.floor((new Date(by).getTime() - now) / 3_600_000);
  if (missed) return <Tag kind="bad">{t(done ? "desk.doneLate" : "desk.missed")}</Tag>;
  if (done) return <Tag>{t("desk.inTime")}</Tag>;
  return (
    <>
      {dateTime(by, language)}
      <span className="block text-sm text-muted">{hours >= 48 ? t("desk.days", { n: Math.floor(hours / 24) }) : t("desk.hours", { n: Math.max(0, hours) })}</span>
    </>
  );
}

function Officer() {
  const { t } = useI18n();
  const key = useKeys();
  const query = useQuery({ queryKey: key("officer"), queryFn: ({ signal }) => unwrap(client.GET("/api/grievances/officer", { signal })) });
  const save = useChange<unknown>();
  const o = query.data;
  return (
    <Panel title={t("desk.officer")}>
      <p className="max-w-prose">{t("desk.officerHelp")}</p>
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {o && (
        <form
          key={o.row_version}
          className="grid gap-4 sm:max-w-md"
          onSubmit={(e) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            save.mutate(() => unwrap(client.PUT("/api/grievances/officer", { body: { name: v.name ?? "", email: v.email ?? "", row_version: o.row_version } })));
          }}
        >
          <ErrorNotice error={save.error} />
          <TextField name="name" label={t("people.name")} defaultValue={o.name} minLength={2} maxLength={120} required />
          <TextField name="email" type="email" label={t("desk.email")} defaultValue={o.email} required />
          <div>
            <Button type="submit" busy={save.isPending}>
              {t("app.save")}
            </Button>
          </div>
        </form>
      )}
    </Panel>
  );
}

export function DeskHome() {
  const { t, language } = useI18n();
  const key = useKeys();
  const list = useQuery({ queryKey: key("grievances"), queryFn: ({ signal }) => unwrap(client.GET("/api/grievances", { signal })) });
  return (
    <Page title={t("nav.grievances")}>
      <Panel>
        <p className="max-w-prose">{t("desk.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("desk.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("nav.grievances")}
            rows={list.data}
            rowKey={(g: Row) => g.id}
            columns={[
              { label: t("desk.number"), cell: (g) => <Link to={`/grievances/${g.id}`}>{t("desk.title", { number: g.number })}</Link> },
              { label: t("desk.topic"), cell: (g) => named(t, "complaint.topic", g.topic) },
              { label: t("desk.received"), cell: (g) => dateTime(g.received_at, language) },
              { label: t("people.status"), cell: (g) => <Tag>{named(t, "desk.state", g.state)}</Tag> },
              { label: t("desk.first"), cell: (g) => <Deadline by={g.acknowledge_by} done={g.acknowledged_at} missed={g.acknowledge_missed_at} /> },
              { label: t("desk.decision"), cell: (g) => <Deadline by={g.resolve_by} done={g.resolved_at} missed={g.resolve_missed_at} /> },
            ]}
          />
        )}
      </Panel>
      <Officer />
    </Page>
  );
}

type Step = "answer" | "note" | "resolve";

function Act({ id, step }: { id: string; step: Step }) {
  const { t } = useI18n();
  const send = useChange<unknown>();
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const v = formValues(form);
    const params = { path: { grievance_id: id } };
    const text = v.text ?? "";
    const outcome = (["upheld", "partly_upheld", "not_upheld"] as const).find((o) => o === v.outcome) ?? "upheld";
    send.mutate(async () => {
      if (step === "answer") await unwrap(client.POST("/api/grievances/{grievance_id}/answer", { params, body: { text, waiting: v.waiting === "on" } }));
      else if (step === "note") await unwrap(client.POST("/api/grievances/{grievance_id}/note", { params, body: { text } }));
      else await unwrap(client.POST("/api/grievances/{grievance_id}/resolve", { params, body: { text, outcome } }));
      form.reset();
    });
  };
  return (
    <form className="grid gap-4" onSubmit={submit}>
      <ErrorNotice error={send.error} />
      {step === "resolve" && (
        <SelectField name="outcome" label={t("desk.outcome")}>
          {(["upheld", "partly_upheld", "not_upheld"] as const).map((o) => (
            <option key={o} value={o}>
              {t(`desk.outcome.${o}`)}
            </option>
          ))}
        </SelectField>
      )}
      <TextArea name="text" label={t(`desk.text.${step}`)} hint={step === "note" ? undefined : t("desk.named")} rows={3} minLength={2} maxLength={5000} required />
      {step === "answer" && <Check name="waiting" label={t("desk.waiting")} hint={t("desk.waitingHint")} />}
      <div>
        <Button type="submit" kind={step === "note" ? "plain" : "primary"} busy={send.isPending}>
          {t(`desk.send.${step}`)}
        </Button>
      </div>
    </form>
  );
}

export function DeskDetail() {
  const { t, language } = useI18n();
  const { grievanceId = "" } = useParams();
  const key = useKeys();
  const query = useQuery({
    queryKey: key("grievances", grievanceId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/grievances/{grievance_id}", { params: { path: { grievance_id: grievanceId } }, signal })),
  });
  const g = query.data;
  if (!g)
    return (
      <Page title={t("nav.grievances")}>
        {query.error ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : <Loading />}
      </Page>
    );
  return (
    <Page title={t("desk.title", { number: g.number })}>
      <Panel>
        <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[10rem_1fr] sm:gap-y-2">
          <dt className="text-muted">{t("people.status")}</dt>
          <dd>
            {named(t, "desk.state", g.state)}
            {g.outcome && <> ({named(t, "desk.outcome", g.outcome)})</>}
          </dd>
          <dt className="text-muted">{t("desk.topic")}</dt>
          <dd>{named(t, "complaint.topic", g.topic)}</dd>
          <dt className="text-muted">{t("desk.from")}</dt>
          <dd>
            {g.name ? <bdi>{g.name}</bdi> : t("desk.noName")} {g.has_account && <Tag>{t("desk.account")}</Tag>}
            {g.email && (
              <span className="block">
                <bdi>{g.email}</bdi>
              </span>
            )}
          </dd>
          <dt className="text-muted">{t("people.language")}</dt>
          <dd>{isLanguage(g.language) ? LANGUAGES[g.language] : g.language}</dd>
          <dt className="text-muted">{t("desk.first")}</dt>
          <dd>
            <Deadline by={g.acknowledge_by} done={g.acknowledged_at} missed={g.acknowledge_missed_at} />
          </dd>
          <dt className="text-muted">{t("desk.decision")}</dt>
          <dd>
            <Deadline by={g.resolve_by} done={g.resolved_at} missed={g.resolve_missed_at} />
          </dd>
        </dl>
      </Panel>
      <Panel title={t("desk.history")}>
        <ul className="grid gap-3">
          <li className="border-s-4 border-line ps-3">
            <p className="text-sm text-muted">{dateTime(g.received_at, language)}</p>
            <p dir="auto" className="whitespace-pre-line">
              {g.text || t("desk.erased")}
            </p>
          </li>
          {g.entries.map((e, n) => (
            <li key={n} className={`border-s-4 ps-3 ${e.kind === "answer" ? "border-accent" : "border-line"}`}>
              <p className="text-sm">
                <strong>{named(t, "desk.entry", e.kind)}</strong> {e.by_name && <bdi>{e.by_name}</bdi>} <span className="text-muted">{dateTime(e.at, language)}</span>
              </p>
              <p dir="auto" className="whitespace-pre-line">{e.text}</p>
            </li>
          ))}
        </ul>
      </Panel>
      {g.own && <Notice>{t("desk.own")}</Notice>}
      {!g.own && g.state !== "resolved" && (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          <Panel title={t("desk.answer")}>
            <Act id={g.id} step="answer" />
          </Panel>
          <Panel title={t("desk.close")}>
            <Act id={g.id} step="resolve" />
          </Panel>
        </div>
      )}
      {!g.own && (
        <Panel title={t("desk.note")}>
          <Act id={g.id} step="note" />
        </Panel>
      )}
    </Page>
  );
}
