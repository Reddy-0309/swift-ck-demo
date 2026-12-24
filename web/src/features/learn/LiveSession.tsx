import { useQuery } from "@tanstack/react-query";
import { MapPin, Video } from "lucide-react";
import { type SyntheticEvent } from "react";
import { Link } from "react-router";
import { Button, ErrorNotice, Notice, Panel, Tag, TextArea } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { period } from "@/lib/format";
import { direction, useI18n } from "@/lib/i18n";
import { useLearnChange, useLearnKeys, type Content, type StepPath } from "./parts";

type Card = Schemas["SessionCard"];

const SCORES = [1, 2, 3, 4, 5];

function Rate({ session }: { session: Card }) {
  const { t } = useI18n();
  const send = useLearnChange<unknown>();
  if (send.isSuccess) return <Notice kind="done">{t("rate.thanks")}</Notice>;
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { rating: Number(v["rating"]), comment: v["comment"] ?? "" };
    if (!send.isPending) send.mutate(() => unwrap(client.POST("/api/learn/sessions/{session_id}/rating", { params: { path: { session_id: session.id } }, body })));
  };
  return (
    <form className="grid gap-3" onSubmit={submit}>
      <fieldset>
        <legend className="font-semibold">{t("rate.title")}</legend>
        <p className="text-sm text-muted">{t("rate.scale")}</p>
        <div className="flex flex-wrap gap-2">
          {SCORES.map((n) => (
            <label key={n} className="flex min-h-11 min-w-11 items-center gap-2 px-1">
              <input type="radio" name="rating" value={n} required className="size-5 accent-brand" />
              <bdi>{n}</bdi>
            </label>
          ))}
        </div>
      </fieldset>
      <TextArea name="comment" maxLength={2000} label={t("rate.comment")} hint={t("rate.private")} />
      <ErrorNotice error={send.error} />
      <div>
        <Button type="submit" busy={send.isPending}>
          {t("rate.send")}
        </Button>
      </div>
    </form>
  );
}

/** When and where. The time is the organisation's, so it matches the clock on the wall there. */
function Facts({ session }: { session: Card }) {
  const { t, language } = useI18n();
  const Icon = session.online ? Video : MapPin;
  return (
    <div className="grid gap-1">
      <p className="text-lg font-semibold">{period(session.starts_at, session.ends_at, session.timezone, language)}</p>
      <p className="flex items-start gap-2">
        <Icon aria-hidden className="mt-1 size-4 shrink-0" />
        <span>{session.place ? <In language={session.language}>{session.place}</In> : t("sessions.online")}</span>
      </p>
      {session.instructor && <p className="text-muted">{t("sessions.with", { name: session.instructor })}</p>}
      <p className="text-sm text-muted">{t("sessions.zone", { zone: session.timezone })}</p>
    </div>
  );
}

function Place({ session }: { session: Card }) {
  const { t } = useI18n();
  if (session.cancelled) return <Tag kind="bad">{t("sessions.cancelled")}</Tag>;
  if (session.attended === true) return <Tag kind="good">{t("sessions.attended")}</Tag>;
  if (session.attended === false) return <Tag kind="bad">{t("sessions.missed")}</Tag>;
  if (session.mine) return <Tag kind={session.mine === "booked" ? "good" : "strong"}>{t(`sessions.${session.mine}`)}</Tag>;
  return <span className="text-muted">{session.seats_left > 0 ? t("sessions.left", { n: session.seats_left }) : t("sessions.full")}</span>;
}

function Meeting({ session }: { session: Card }) {
  const { t } = useI18n();
  if (session.mine !== "booked" || session.cancelled || session.attended !== null) return null;
  return (
    <>
      {session.link && (
        <p>
          <a href={session.link} target="_blank" rel="noreferrer noopener" className="btn">
            {t("sessions.open")}
          </a>
        </p>
      )}
      {!session.online && <p>{t("sessions.scan")}</p>}
    </>
  );
}

export function LiveSession({ content, language, path }: { content: Content; language: string; path: StepPath }) {
  const { t } = useI18n();
  const change = useLearnChange<unknown>();
  const sessions = content.sessions ?? [];
  const params = (id: string) => ({ params: { path: { ...path, session_id: id } } });
  const taken = sessions.some((s) => s.mine && !s.cancelled);
  const at = "/api/learn/courses/{course_id}/steps/{step_id}/sessions/{session_id}" as const;
  return (
    <Panel title={content.done ? t("kind.session") : t("sessions.choose")}>
      {content.note && (
        <p lang={language} dir={direction(language)} className="max-w-prose whitespace-pre-line">
          {content.note}
        </p>
      )}
      <ErrorNotice error={change.error} />
      {sessions.length === 0 && <p>{t("sessions.none")}</p>}
      <ul className="divide-y divide-line">
        {sessions.map((s) => (
          <li key={s.id} className="grid gap-3 py-4 first:pt-0 last:pb-0">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <Facts session={s} />
              <Place session={s} />
            </div>
            <Meeting session={s} />
            {!s.cancelled && s.attended === null && !content.done && (
              <div>
                {s.mine ? (
                  <Button busy={change.isPending} onClick={() => change.mutate(() => unwrap(client.DELETE(at, params(s.id))))}>
                    {t("sessions.leave")}
                  </Button>
                ) : (
                  !taken && (
                    <Button kind={s.seats_left > 0 ? "primary" : "plain"} busy={change.isPending} onClick={() => change.mutate(() => unwrap(client.POST(at, params(s.id))))}>
                      {t(s.seats_left > 0 ? "sessions.book" : "sessions.wait")}
                    </Button>
                  )
                )}
              </div>
            )}
            {s.may_rate && <Rate session={s} />}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

/** On the first page of Learn: the dates this person has. Says nothing when there are none. */
export function ComingSessions() {
  const { t } = useI18n();
  const key = useLearnKeys();
  const list = useQuery({ queryKey: key("sessions"), queryFn: ({ signal }) => unwrap(client.GET("/api/learn/sessions", { signal })) });
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data?.length) return null;
  return (
    <Panel title={t("sessions.yours")}>
      <ul className="divide-y divide-line">
        {list.data.map((s) => (
          <li key={s.id} className="grid gap-3 py-4 first:pt-0 last:pb-0">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h3>
                  <Link to={`/learn/${s.course_id}`} className="flex min-h-11 items-center">
                    <In language={s.language}>{s.title}</In>
                  </Link>
                </h3>
                <Facts session={s} />
              </div>
              <Place session={s} />
            </div>
            <Meeting session={s} />
            {s.may_rate && <Rate session={s} />}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
