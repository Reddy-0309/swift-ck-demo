import { useState } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { useDirectory } from "@/features/courses/data";
import { Picker } from "@/features/courses/parts";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime, period } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSessionDetail } from "./data";
import { PlanDialog } from "./PlanDialog";

type Session = Schemas["SessionDetail"];
type Row = Schemas["RosterRow"];

function AddDialog({ session, onDone, onClose }: { session: Session; onDone: (seats: Schemas["SeatsOut"]) => void; onClose: () => void }) {
  const { t } = useI18n();
  const people = useDirectory();
  const [chosen, setChosen] = useState<string[]>([]);
  const add = useChange<Schemas["SeatsOut"]>((r) => {
    onDone(r);
    onClose();
  });
  const have = new Set(session.people.filter((p) => p.state !== "cancelled").map((p) => p.user_id));
  return (
    <Dialog title={t("training.add")} onClose={onClose}>
      <div className="grid gap-4">
        <p>{t("training.addHelp")}</p>
        <ErrorNotice error={add.error ?? people.error} />
        {people.isPending && <Loading />}
        <Picker
          label={t("training.people")}
          options={(people.data ?? []).filter((p) => !have.has(p.id)).map((p) => ({ id: p.id, name: p.name, note: p.login_id }))}
          chosen={chosen}
          onChange={setChosen}
        />
        <div>
          <Button
            kind="primary"
            disabled={chosen.length === 0}
            busy={add.isPending}
            onClick={() => add.mutate(() => unwrap(client.POST("/api/sessions/{session_id}/people", { params: { path: { session_id: session.id } }, body: { user_ids: chosen } })))}
          >
            {t("training.add")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function Attendance({ row }: { row: Row }) {
  const { t, language } = useI18n();
  if (row.attended === null) return <span className="text-muted">{named(t, "seat", row.state)}</span>;
  return (
    <>
      <Tag kind={row.attended ? "good" : "bad"}>{t(row.attended ? "training.present" : "training.absent")}</Tag>
      <span className="block text-sm text-muted">
        {t(row.by_code ? "training.byCode" : "training.byStaff")}
        {row.marked_at && `, ${dateTime(row.marked_at, language)}`}
      </span>
    </>
  );
}

function Roster({ session }: { session: Session }) {
  const { t } = useI18n();
  const { can } = useMe();
  const change = useChange<unknown>();
  const [adding, setAdding] = useState(false);
  const [note, setNote] = useState("");
  const manage = can("session.manage") && !session.cancelled;
  const path = (row: Row) => ({ params: { path: { session_id: session.id, user_id: row.user_id } } });
  const mark = (row: Row, attended: boolean) =>
    change.mutate(() => unwrap(client.PUT("/api/sessions/{session_id}/people/{user_id}/attendance", { ...path(row), body: { attended } })));
  const people = session.people.filter((p) => p.state !== "cancelled" || p.attended !== null);
  return (
    <Panel title={t("training.people")}>
      {manage && (
        <div>
          <Button onClick={() => setAdding(true)}>{t("training.add")}</Button>
        </div>
      )}
      {note && <Notice kind="done">{note}</Notice>}
      {adding && <AddDialog session={session} onDone={(r) => setNote(t("training.added", { ...r }))} onClose={() => setAdding(false)} />}
      <ErrorNotice error={change.error} />
      {people.length === 0 && <p>{t("training.noPeople")}</p>}
      {people.length > 0 && (
        <Table
          caption={t("training.people")}
          rowKey={(p) => p.user_id}
          rows={people}
          columns={[
            {
              label: t("courses.name"),
              cell: (p) => (
                <>
                  <span className="font-semibold">{p.name}</span> <bdi className="text-muted">{p.login_id}</bdi>
                </>
              ),
            },
            { label: t("training.attendance"), cell: (p) => <Attendance row={p} /> },
            {
              label: t("training.change"),
              cell: (p) =>
                !session.cancelled && (
                  <div className="flex flex-wrap gap-2">
                    {p.state === "booked" && p.attended !== true && (
                      <Button aria-label={t("training.markPresent", { name: p.name })} busy={change.isPending} onClick={() => mark(p, true)}>
                        {t("training.present")}
                      </Button>
                    )}
                    {p.state === "booked" && p.attended !== false && (
                      <Button aria-label={t("training.markAbsent", { name: p.name })} busy={change.isPending} onClick={() => mark(p, false)}>
                        {t("training.absent")}
                      </Button>
                    )}
                    {manage && p.attended === null && (
                      <Button
                        aria-label={t("courses.remove", { name: p.name })}
                        busy={change.isPending}
                        onClick={() => {
                          if (confirm(t("training.removeSure", { name: p.name }))) change.mutate(() => unwrap(client.DELETE("/api/sessions/{session_id}/people/{user_id}", path(p))));
                        }}
                      >
                        {t("enrol.remove")}
                      </Button>
                    )}
                  </div>
                ),
            },
          ]}
        />
      )}
    </Panel>
  );
}

function Feedback({ session }: { session: Session }) {
  const { t } = useI18n();
  return (
    <Panel title={t("training.feedback")}>
      {session.average === null ? (
        <p>{t("training.noFeedback")}</p>
      ) : (
        <>
          <p className="font-semibold">{t("training.average", { average: session.average.toFixed(1), n: session.ratings })}</p>
          <ul className="grid gap-2">
            {session.comments.map((c, i) => (
              <li key={i} className="border-s-4 border-line ps-3 whitespace-pre-line">
                {c}
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}

export function Component() {
  const { t, language } = useI18n();
  const { can, org } = useMe();
  const { sessionId = "" } = useParams();
  const query = useSessionDetail(sessionId);
  const session = query.data;
  const [changing, setChanging] = useState(false);
  const cancel = useChange<unknown>();
  const manage = can("session.manage") && session && !session.cancelled;
  return (
    <Page
      title={session?.title ?? t("nav.sessions")}
      actions={
        <Link to="/sessions" className="btn">
          {t("training.back")}
        </Link>
      }
    >
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {session && (
        <>
          <Panel>
            {session.cancelled && <Notice kind="error">{t("sessions.cancelled")}</Notice>}
            <div>
              <p className="text-lg font-semibold">{period(session.starts_at, session.ends_at, org.timezone, language)}</p>
              <p className="text-sm text-muted">{t("training.zone", { zone: org.timezone })}</p>
            </div>
            <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[10rem_1fr]">
              <dt className="text-muted">{t("training.step")}</dt>
              <dd lang={session.language}>{session.course}</dd>
              <dt className="text-muted">{t("training.place")}</dt>
              <dd>{session.place || t("sessions.online")}</dd>
              {session.meeting_url && (
                <>
                  <dt className="text-muted">{t("training.link")}</dt>
                  <dd className="break-all">
                    <a href={session.meeting_url} target="_blank" rel="noreferrer noopener">
                      <bdi>{session.meeting_url}</bdi>
                    </a>
                  </dd>
                </>
              )}
              <dt className="text-muted">{t("training.instructor")}</dt>
              <dd>{session.instructor ?? t("training.nobody")}</dd>
              <dt className="text-muted">{t("training.capacity")}</dt>
              <dd>
                {t("training.seats", { booked: session.booked, capacity: session.capacity })}
                {session.waiting > 0 && `, ${t("training.waiting", { n: session.waiting })}`}
              </dd>
            </dl>
            <ErrorNotice error={cancel.error} />
            {!session.cancelled && (
              <div className="flex flex-wrap gap-3">
                <Link to={`/sessions/${session.id}/code`} className="btn btn-primary">
                  {t("training.showCode")}
                </Link>
                {manage && (
                  <>
                    <Button onClick={() => setChanging(true)}>{t("training.change")}</Button>
                    <Button
                      kind="danger"
                      busy={cancel.isPending}
                      onClick={() => {
                        if (confirm(t("training.cancelSure"))) cancel.mutate(() => unwrap(client.POST("/api/sessions/{session_id}/cancel", { params: { path: { session_id: session.id } } })));
                      }}
                    >
                      {t("training.cancel")}
                    </Button>
                  </>
                )}
              </div>
            )}
          </Panel>
          {changing && <PlanDialog session={session} onClose={() => setChanging(false)} />}
          <Roster session={session} />
          <Feedback session={session} />
        </>
      )}
    </Page>
  );
}
