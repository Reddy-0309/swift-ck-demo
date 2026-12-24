import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { In } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day, dayIn, wallTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useChecklists } from "./data";

type Teammate = Schemas["Teammate"];
type Seen = Schemas["ObservationIn"]["results"][string];
const ANSWERS: Seen[] = ["yes", "no", "na"];

function Observe({ person, onClose }: { person: Teammate; onClose: () => void }) {
  const { t, language } = useI18n();
  const { org } = useMe();
  const key = useKeys();
  const lists = useChecklists();
  const past = useQuery({
    queryKey: key("observations", person.user_id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/team/{user_id}/observations", { params: { path: { user_id: person.user_id } }, signal })),
  });
  const [chosen, setChosen] = useState("");
  const save = useChange<unknown>(onClose);
  const list = lists.data?.find((c) => c.id === chosen) ?? lists.data?.[0];
  const [today] = useState(() => wallTime(Date.now(), org.timezone).slice(0, 10));
  return (
    <Dialog wide title={t("team.observeName", { name: person.name })} onClose={onClose}>
      <div className="grid gap-5">
        {lists.error && <ErrorNotice error={lists.error} onRetry={() => void lists.refetch()} />}
        {lists.isPending && <Loading />}
        {lists.data?.length === 0 && <Notice>{t("team.noChecklists")}</Notice>}
        {list && (
          <form
            key={list.id}
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              const form = formValues(e.currentTarget);
              const results = Object.fromEntries(list.items.map((i) => [i.key, ANSWERS.find((a) => a === form[i.key]) ?? "na"]));
              save.mutate(() =>
                unwrap(
                  client.POST("/api/team/observations", {
                    body: { checklist_id: list.id, user_id: person.user_id, day: form.day ?? "", results, note: form.note ?? "" },
                  }),
                ),
              );
            }}
          >
            <ErrorNotice error={save.error} />
            <SelectField label={t("team.checklist")} value={list.id} onChange={(e) => setChosen(e.target.value)}>
              {lists.data?.map((c) => (
                <option key={c.id} value={c.id} lang={c.language}>
                  {c.title}
                </option>
              ))}
            </SelectField>
            <TextField type="date" name="day" label={t("team.day")} defaultValue={today} max={today} required />
            {list.items.map((i) => (
              <fieldset key={i.key} className="grid gap-1 border-t border-line pt-3">
                <legend className="float-start mb-1 w-full font-semibold">
                  <In language={list.language}>{i.text}</In>
                </legend>
                <div className="flex flex-wrap gap-x-5">
                  {ANSWERS.map((a) => (
                    <label key={a} className="flex min-h-11 items-center gap-2">
                      <input type="radio" name={i.key} value={a} required className="size-5 accent-brand" />
                      {t(`team.${a}`)}
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}
            <TextArea name="note" label={t("team.note")} hint={t("team.noteHint")} rows={3} maxLength={1000} />
            <div>
              <Button type="submit" kind="primary" busy={save.isPending}>
                {t("team.saveObservation")}
              </Button>
            </div>
          </form>
        )}
        <section className="grid gap-2">
          <h3 className="text-lg font-bold">{t("team.past")}</h3>
          {past.error && <ErrorNotice error={past.error} onRetry={() => void past.refetch()} />}
          {past.isPending && <Loading />}
          {past.data?.length === 0 && <p className="text-muted">{t("team.noPast")}</p>}
          {past.data && past.data.length > 0 && (
            <ul className="divide-y divide-line">
              {past.data.map((o) => (
                <li key={o.id} className="py-2">
                  {day(o.day, language)}, <In language={o.language}>{o.checklist}</In>: {t("team.counts", { yes: o.yes, no: o.no })}
                  {o.note && <span className="block text-muted wrap-anywhere">{o.note}</span>}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </Dialog>
  );
}

const WEEK = 7 * 24 * 3600_000;

function Course({ course }: { course: Schemas["StuckCourse"] }) {
  const { t, language } = useI18n();
  const { org, can } = useMe();
  const send = useChange<unknown>();
  const [opened] = useState(Date.now);
  const asked = course.nudged_at !== null && opened - Date.parse(course.nudged_at) < WEEK;
  return (
    <li className="grid gap-2 py-3">
      <p className="flex flex-wrap items-center gap-2">
        <In language={course.language}>{course.title}</In>
        {course.signs.map((s) => (
          <Tag key={s} kind={s === "overdue" || s === "no_attempts" ? "bad" : "strong"}>
            {t(`team.sign.${s}`)}
          </Tag>
        ))}
      </p>
      <p className="text-sm text-muted">
        {course.due_on && <>{t("team.due", { day: day(course.due_on, language) })} </>}
        {course.last_active_at ? t("team.lastActive", { day: dayIn(course.last_active_at, org.timezone, language) }) : t("team.neverActive")}
      </p>
      <ErrorNotice error={send.error} />
      {can("learner.nudge") && (
        <div>
          {asked && course.nudged_at ? (
            <p>{t("team.asked", { day: dayIn(course.nudged_at, org.timezone, language) })}</p>
          ) : (
            <Button busy={send.isPending} onClick={() => send.mutate(() => unwrap(client.POST("/api/team/nudges/{enrolment_id}", { params: { path: { enrolment_id: course.enrolment_id } } })))}>
              {t("team.nudge")}
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const team = useQuery({ queryKey: key("team"), queryFn: ({ signal }) => unwrap(client.GET("/api/team", { signal })) });
  const [person, setPerson] = useState<Teammate | null>(null);
  const stuck = team.data?.filter((p) => p.stuck.length > 0) ?? [];
  return (
    <Page title={t("nav.team")}>
      <p className="max-w-prose">{t("team.help")}</p>
      {person && <Observe person={person} onClose={() => setPerson(null)} />}
      {team.error && <ErrorNotice error={team.error} onRetry={() => void team.refetch()} />}
      {team.isPending && <Loading />}
      {team.data?.length === 0 && <Notice>{t("team.none")}</Notice>}
      {team.data && team.data.length > 0 && (
        <>
          <Panel title={t("team.stuck")}>
            {stuck.length === 0 && <Notice kind="done">{t("team.noneStuck")}</Notice>}
            {stuck.map((p) => (
              <section key={p.user_id}>
                <h3 className="text-lg font-bold">{p.name}</h3>
                <ul className="divide-y divide-line">
                  {p.stuck.map((c) => (
                    <Course key={c.enrolment_id} course={c} />
                  ))}
                </ul>
              </section>
            ))}
            <p className="max-w-prose text-sm text-muted">{t("team.stuckMeans")}</p>
          </Panel>
          <Panel title={t("team.everyone")}>
            <Table
              caption={t("team.everyone")}
              rows={team.data}
              rowKey={(p) => p.user_id}
              columns={[
                { label: t("people.name"), cell: (p) => <strong>{p.name}</strong> },
                { label: t("team.observations"), cell: (p) => p.observations },
                ...(can("observation.record")
                  ? [{ label: t("team.atWork"), cell: (p: Teammate) => <Button aria-label={t("team.observeName", { name: p.name })} onClick={() => setPerson(p)}>{t("team.observe")}</Button> }]
                  : []),
              ]}
            />
          </Panel>
        </>
      )}
    </Page>
  );
}
