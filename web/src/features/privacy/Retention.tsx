import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { dateTime, dayIn } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { PersonPicker } from "./PersonPicker";

type Period = Schemas["PeriodOut"];
type Category = Schemas["PurgeNew"]["category"];
const isCategory = (c: string): c is Category => ["events", "security", "usage", "people", "complaints"].includes(c);

function PeriodRow({ period, held }: { period: Period; held: boolean }) {
  const { t } = useI18n();
  const save = useChange<unknown>();
  const plan = useChange<unknown>();
  const { category } = period;
  if (!isCategory(category)) return null;
  return (
    <li className="grid gap-3 py-4">
      <h3>{named(t, "retention.of", category)}</h3>
      <p className="max-w-prose">{named(t, "retention.means", category)}</p>
      <ErrorNotice error={save.error ?? plan.error} />
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          const years = Number(formValues(e.currentTarget).years);
          save.mutate(() =>
            unwrap(client.PUT("/api/privacy/retention/{category}", { params: { path: { category } }, body: { years, row_version: period.row_version } })),
          );
        }}
      >
        <TextField
          key={period.row_version}
          name="years"
          type="number"
          inputMode="numeric"
          min={period.shortest}
          max={period.longest}
          defaultValue={period.years}
          label={t("retention.years", { name: named(t, "retention.of", category) })}
          hint={t("retention.limits", { low: period.shortest, high: period.longest, usual: period.default })}
          required
        />
        <Button type="submit" busy={save.isPending}>
          {t("app.save")}
        </Button>
        <Button busy={plan.isPending} disabled={held} onClick={() => plan.mutate(() => unwrap(client.POST("/api/privacy/purges", { body: { category } })))}>
          {t("retention.plan")}
        </Button>
      </form>
    </li>
  );
}

function Runs({ runs, held }: { runs: Schemas["PurgeOut"][]; held: boolean }) {
  const { t, language } = useI18n();
  const { org } = useMe();
  const refresh = useChange<unknown>();
  const approve = useConfirmed(
    (id: string) => unwrap(client.POST("/api/privacy/purges/{purge_id}/approve", { params: { path: { purge_id: id } } })),
    () => refresh.mutate(() => Promise.resolve()),
  );
  return (
    <Panel title={t("retention.runs")}>
      <p className="max-w-prose">{t("retention.runsHelp")}</p>
      <ErrorNotice error={approve.error} />
      {runs.length === 0 ? (
        <Notice>{t("retention.noRuns")}</Notice>
      ) : (
        <Table
          caption={t("retention.runs")}
          rows={runs}
          rowKey={(r) => r.id}
          columns={[
            { label: t("retention.what"), cell: (r) => <strong>{named(t, "retention.of", r.category)}</strong> },
            { label: t("retention.before"), cell: (r) => dayIn(r.before, org.timezone, language) },
            {
              label: t("retention.counts"),
              cell: (r) => (
                <ul>
                  {Object.entries(r.counts).map(([table, n]) => (
                    <li key={table}>
                      {named(t, "retention.table", table)}: {n}
                    </li>
                  ))}
                </ul>
              ),
            },
            {
              label: t("people.status"),
              cell: (r) => (
                <>
                  <Tag>{t(r.finished_at ? "retention.deleted" : r.approved_at ? "retention.running" : "retention.dry")}</Tag>
                  <span className="block text-sm text-muted">{dateTime(r.finished_at ?? r.approved_at ?? r.created_at, language)}</span>
                  {r.automatic && <span className="block text-sm">{t("retention.automatic")}</span>}
                </>
              ),
            },
            {
              label: t("privacy.next"),
              cell: (r) =>
                r.may_approve ? (
                  <Button kind="danger" busy={approve.isPending} disabled={held} aria-label={t("retention.approveName", { name: named(t, "retention.of", r.category) })} onClick={() => approve.mutate(r.id)}>
                    {t("retention.approve")}
                  </Button>
                ) : r.approved_at ? (
                  ""
                ) : (
                  t("privacy.another")
                ),
            },
          ]}
        />
      )}
      {approve.dialog}
    </Panel>
  );
}

export function Retention() {
  const { t } = useI18n();
  const key = useKeys();
  const query = useQuery({
    queryKey: key("retention"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/privacy/retention", { signal })),
    refetchInterval: (q) => (q.state.data?.runs.some((r) => r.approved_at && !r.finished_at) ? 3000 : false),
  });
  const r = query.data;
  return (
    <>
      <Panel title={t("retention.title")}>
        <p className="max-w-prose">{t("retention.help")}</p>
        {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
        {query.isPending && <Loading />}
        {r?.held && <Notice kind="info">{t("retention.held")}</Notice>}
        {r && (
          <ul className="divide-y divide-line">
            {r.periods.map((p) => (
              <PeriodRow key={p.category} period={p} held={r.held} />
            ))}
          </ul>
        )}
      </Panel>
      {r && <Runs runs={r.runs} held={r.held} />}
    </>
  );
}

function Place({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const [everybody, setEverybody] = useState(false);
  const add = useChange<unknown>(onClose);
  return (
    <Dialog title={t("holds.place")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          add.mutate(() => unwrap(client.POST("/api/privacy/holds", { body: { user_id: everybody ? null : (v.user_id ?? null), reason: v.reason ?? "" } })));
        }}
      >
        <ErrorNotice error={add.error} />
        <Check label={t("holds.everybody")} checked={everybody} onChange={(e) => setEverybody(e.target.checked)} />
        {!everybody && <PersonPicker />}
        <TextArea name="reason" label={t("holds.reason")} hint={t("holds.reasonHint")} minLength={3} maxLength={2000} required />
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("holds.place")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Holds() {
  const { t, language } = useI18n();
  const { org } = useMe();
  const key = useKeys();
  const [placing, setPlacing] = useState(false);
  const refresh = useChange<unknown>();
  const list = useQuery({ queryKey: key("holds"), queryFn: ({ signal }) => unwrap(client.GET("/api/privacy/holds", { signal })) });
  const lift = useConfirmed(
    (id: string) => unwrap(client.DELETE("/api/privacy/holds/{hold_id}", { params: { path: { hold_id: id } } })),
    () => refresh.mutate(() => Promise.resolve()),
  );
  return (
    <Panel title={t("holds.title")}>
      <p className="max-w-prose">{t("holds.help")}</p>
      <div>
        <Button onClick={() => setPlacing(true)}>{t("holds.place")}</Button>
      </div>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      <ErrorNotice error={lift.error} />
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("holds.none")}</Notice>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("holds.title")}
          rows={list.data}
          rowKey={(h) => h.id}
          columns={[
            { label: t("holds.who"), cell: (h) => (h.user_id ? <bdi>{h.name || t("privacy.erased")}</bdi> : t("holds.everybody")) },
            { label: t("holds.reason"), cell: (h) => <span dir="auto">{h.reason}</span> },
            { label: t("holds.since"), cell: (h) => dayIn(h.created_at, org.timezone, language) },
            {
              label: t("privacy.next"),
              cell: (h) =>
                h.lifted_at ? (
                  t("holds.lifted", { day: dayIn(h.lifted_at, org.timezone, language) })
                ) : (
                  <Button busy={lift.isPending} aria-label={t("holds.liftName", { name: h.user_id ? h.name : t("holds.everybody") })} onClick={() => lift.mutate(h.id)}>
                    {t("holds.lift")}
                  </Button>
                ),
            },
          ]}
        />
      )}
      {lift.dialog}
      {placing && <Place onClose={() => setPlacing(false)} />}
    </Panel>
  );
}
