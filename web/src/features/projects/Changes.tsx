import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Change } from "./data";

const BILLING = ["in_scope", "billable", "retainer"] as const;

function Ask({ projectId, deliverables, onClose }: { projectId: string; deliverables: { id: string; title: string }[]; onClose: () => void }) {
  const { t } = useI18n();
  const ask = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { title: v["title"] ?? "", body: v["body"] ?? "", deliverable_id: v["deliverable"] || null };
    if (!ask.isPending) ask.mutate(() => unwrap(client.POST("/api/projects/{project_id}/changes", { params: { path: { project_id: projectId } }, body })));
  };
  return (
    <Dialog title={t("changes.ask")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={ask.error} />
        <TextField name="title" label={t("changes.what")} required maxLength={200} />
        <TextArea name="body" label={t("changes.why")} required maxLength={4000} />
        <SelectField name="deliverable" label={t("changes.about")}>
          <option value="">{t("changes.whole")}</option>
          {deliverables.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title}
            </option>
          ))}
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={ask.isPending}>
            {t("changes.send")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function EstimateDialog({ change, onClose }: { change: Change; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = {
      billing: BILLING.find((b) => b === v["billing"]) ?? ("in_scope" as const), hours: Number(v["hours"] ?? 0), days: Number(v["days"] ?? 0),
      note: v["note"] ?? "", row_version: change.row_version,
    };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/changes/{change_id}/estimate", { params: { path: { change_id: change.id } }, body })));
  };
  return (
    <Dialog title={t("changes.estimateNamed", { name: change.title })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <SelectField name="billing" label={t("changes.billing")} defaultValue={change.billing ?? "in_scope"}>
          {BILLING.map((b) => (
            <option key={b} value={b}>
              {t(`billing.${b}`)}
            </option>
          ))}
        </SelectField>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField name="hours" type="number" min={0} max={10000} step={0.25} label={t("changes.hours")} defaultValue={change.hours} required />
          <TextField name="days" type="number" min={0} max={400} label={t("changes.days")} hint={t("changes.daysHint")} defaultValue={change.days} required />
        </div>
        <TextArea name="note" label={t("changes.explain")} maxLength={2000} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("changes.sendEstimate")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function DecideDialog({ change, onClose }: { change: Change; onClose: () => void }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const save = useChange<unknown>(onClose);
  const decide = (accept: boolean) =>
    save.mutate(() =>
      unwrap(client.PUT("/api/changes/{change_id}/decision", { params: { path: { change_id: change.id } }, body: { accept, note, row_version: change.row_version } })),
    );
  return (
    <Dialog title={t("changes.decideNamed", { name: change.title })} onClose={onClose}>
      <div className="grid gap-4">
        <ErrorNotice error={save.error} />
        <Cost change={change} />
        <TextArea label={t("board.note")} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
        <div className="flex flex-wrap gap-3">
          <Button kind="primary" busy={save.isPending} onClick={() => decide(true)}>
            {t("changes.accept")}
          </Button>
          <Button busy={save.isPending} onClick={() => decide(false)}>
            {t("changes.refuse")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function Cost({ change }: { change: Change }) {
  const { t } = useI18n();
  if (!change.billing) return <p className="text-muted">{t("changes.notEstimated")}</p>;
  return (
    <p>
      {named(t, "billing", change.billing)}. {t("changes.cost", { hours: change.hours, days: change.days })}
    </p>
  );
}

/** Change requests, for the team and for the client. Each side sees the steps that it can take. */
export function Changes({ projectId, deliverables, side }: { projectId: string; deliverables: { id: string; title: string }[]; side: "staff" | "client" }) {
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const params = { path: { project_id: projectId } };
  const list = useQuery({
    queryKey: key("changes", projectId, side),
    queryFn: ({ signal }) =>
      side === "staff"
        ? unwrap(client.GET("/api/projects/{project_id}/changes", { params, signal }))
        : unwrap(client.GET("/api/client/projects/{project_id}/changes", { params, signal })),
  });
  const [open, setOpen] = useState<{ what: "ask" } | { what: "estimate" | "decide"; change: Change } | null>(null);
  const step = useChange<unknown>();
  const close = () => setOpen(null);
  const handle = side === "staff" && can("change_request.manage");
  const next = (change: Change, state: "started" | "done") =>
    step.mutate(() => unwrap(client.PUT("/api/changes/{change_id}/state", { params: { path: { change_id: change.id } }, body: { state, row_version: change.row_version } })));
  const free = (c: Change) => c.billing === "in_scope" && c.state === "estimated";
  return (
    <Panel title={t("projects.changes")}>
      <div className="flex flex-wrap items-center gap-4">
        <Button onClick={() => setOpen({ what: "ask" })}>{t("changes.ask")}</Button>
        {list.data && list.data.retainer.hours > 0 && (
          <p>{t("changes.retainer", { used: list.data.retainer.used, hours: list.data.retainer.hours, month: list.data.retainer.month })}</p>
        )}
      </div>
      <ErrorNotice error={step.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.changes.length === 0 && <Notice>{t("changes.none")}</Notice>}
      <ul className="divide-y divide-line">
        {list.data?.changes.map((c) => (
          <li key={c.id} className="grid gap-2 py-4">
            <h3 className="flex flex-wrap items-center gap-2 font-semibold">
              <bdi className="text-muted">{c.code}</bdi> {c.title}
              <Tag kind={["approved", "started", "done"].includes(c.state) ? "good" : c.state === "declined" ? "bad" : "strong"}>{named(t, "changeState", c.state)}</Tag>
            </h3>
            <p className="whitespace-pre-line">{c.body}</p>
            <p className="text-sm text-muted">
              {c.deliverable ?? t("changes.whole")}. {t("projects.savedBy", { by: c.asked_by ?? t("audit.system"), when: dateTime(c.created_at, "en") })}
            </p>
            <Cost change={c} />
            <div className="flex flex-wrap gap-2">
              {handle && ["asked", "estimated"].includes(c.state) && (
                <Button aria-label={t("changes.estimateNamed", { name: c.title })} onClick={() => setOpen({ what: "estimate", change: c })}>
                  {t("changes.estimate")}
                </Button>
              )}
              {side === "client" && can("milestone.signoff") && c.state === "estimated" && c.billing !== "in_scope" && (
                <Button kind="primary" aria-label={t("changes.decideNamed", { name: c.title })} onClick={() => setOpen({ what: "decide", change: c })}>
                  {t("changes.decide")}
                </Button>
              )}
              {handle && (c.state === "approved" || free(c)) && (
                <Button busy={step.isPending} aria-label={t("changes.startNamed", { name: c.title })} onClick={() => next(c, "started")}>
                  {t("changes.start")}
                </Button>
              )}
              {handle && c.state === "started" && (
                <Button busy={step.isPending} aria-label={t("changes.finishNamed", { name: c.title })} onClick={() => next(c, "done")}>
                  {t("changes.finish")}
                </Button>
              )}
            </div>
            {c.history.length > 0 && (
              <details>
                <summary className="min-h-11 cursor-pointer py-2 font-semibold">{t("projects.history")}</summary>
                <ol className="ms-5 list-decimal">
                  {c.history.map((e) => (
                    <li key={e.id}>
                      {named(t, "event", e.kind)}, {e.by ?? t("audit.system")}, {dateTime(e.at, "en")}
                      {e.note && <span className="block">{e.note}</span>}
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </li>
        ))}
      </ul>
      {open?.what === "ask" && <Ask projectId={projectId} deliverables={deliverables} onClose={close} />}
      {open?.what === "estimate" && <EstimateDialog change={open.change} onClose={close} />}
      {open?.what === "decide" && <DecideDialog change={open.change} onClose={close} />}
    </Panel>
  );
}
