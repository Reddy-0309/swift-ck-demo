import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { Facts } from "@/features/billing/Paper";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime, day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { SeverityField, SEVERITIES, SeverityTag, StateTag } from "./quality";

type Shown = Schemas["DefectOut"];
type Step = Shown["steps"][number];

function SeverityDialog({ of, onClose }: { of: Shown; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  return (
    <Dialog title={t("defect.severityChange")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const body = { severity: SEVERITIES.find((s) => s === v["severity"]) ?? of.severity, note: v["note"] ?? "", row_version: of.row_version };
          if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/defects/{defect_id}/severity", { params: { path: { defect_id: of.id } }, body })));
        }}
      >
        <ErrorNotice error={save.error} />
        <SeverityField value={of.severity} />
        <TextArea name="note" label={t("defect.severityWhy")} hint={t("defect.severityHelp")} maxLength={2000} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function PlanDialog({ of, onClose }: { of: Shown; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  return (
    <Dialog title={t("defect.plan")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const body = { owner_ref: v["owner"] || null, due_on: v["due"] || null, row_version: of.row_version };
          if (!save.isPending) save.mutate(() => unwrap(client.POST("/api/defects/{defect_id}/task", { params: { path: { defect_id: of.id } }, body })));
        }}
      >
        <ErrorNotice error={save.error} />
        <p>{t("defect.planHelp")}</p>
        <SelectField name="owner" label={t("tasks.owner")} defaultValue="">
          <option value="">{t("studio.none")}</option>
          {of.crew.map((c) => (
            <option key={c.ref} value={c.ref}>
              {c.name}
            </option>
          ))}
        </SelectField>
        <TextField name="due" type="date" label={t("tasks.due")} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("defect.plan")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Next({ of }: { of: Shown }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const send = useChange<unknown>(() => setNote(""));
  const params = { path: { defect_id: of.id } };
  const go = (step: Step) =>
    send.mutate(() => unwrap(client.POST("/api/defects/{defect_id}/steps", { params, body: { step, note, row_version: of.row_version } })));
  if (!of.may_edit && !of.steps.length) return null;
  return (
    <Panel title={t("defect.next")}>
      {of.retest_blocked && <Notice>{t(of.retest_blocked === "own_work" ? "defect.wait.own_work" : "defect.wait.no_new_build", { n: of.seen_build })}</Notice>}
      <ErrorNotice error={send.error} />
      <TextArea label={t("defect.note")} hint={t("defect.noteHint")} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      <div className="flex flex-wrap gap-3">
        {of.steps.map((s, i) => (
          <Button key={s} kind={i === 0 ? "primary" : "plain"} busy={send.isPending} disabled={(s === "reopened" || s === "not_a_defect") && !note.trim()} onClick={() => go(s)}>
            {t(`defect.step.${s}`)}
          </Button>
        ))}
        {of.may_edit && (
          <Button
            busy={send.isPending}
            disabled={!note.trim()}
            onClick={() => send.mutate(() => unwrap(client.POST("/api/defects/{defect_id}/notes", { params, body: { text: note } })))}
          >
            {t("defect.addNote")}
          </Button>
        )}
      </div>
    </Panel>
  );
}

function History({ of }: { of: Shown }) {
  const { t } = useI18n();
  return (
    <Panel title={t("defect.history")}>
      <ol className="grid gap-3">
        {of.entries.map((e, i) => (
          <li key={i} className="grid gap-1 border-t border-line pt-3">
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <Tag kind={e.kind === "retested" ? "good" : e.kind === "seen_again" ? "bad" : "plain"}>{named(t, "defectEntry", e.kind)}</Tag>
              {e.severity && <SeverityTag of={e.severity} />}
              {e.build && <span>{t("builds.number", { n: e.build })}</span>}
              <span>{e.by ?? t("defect.somebody")}</span>
              <span className="text-muted">{dateTime(e.at, "en")}</span>
            </p>
            {e.text && <p className="max-w-prose whitespace-pre-line">{e.text}</p>}
          </li>
        ))}
      </ol>
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { defectId = "" } = useParams();
  const key = useKeys();
  const found = useQuery({
    queryKey: key("defect", defectId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/defects/{defect_id}", { params: { path: { defect_id: defectId } }, signal })),
    staleTime: 4 * 60_000, // the picture links work for a few minutes
  });
  const [open, setOpen] = useState<"severity" | "plan" | null>(null);
  const d = found.data;
  if (!d) {
    return (
      <Page title={t("quality.defect")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  const facts: [string, ReactNode][] = [
    [t("defect.number"), <bdi key="c">{d.code}</bdi>],
    [t("quality.found"), <Link key="b" to={`/builds/${d.build_id}`}>{t("builds.number", { n: d.build })}</Link>],
    [t("quality.seen"), t("builds.number", { n: d.seen_build })],
    [t("defect.reportedBy"), d.reported_by ?? t("defect.somebody")],
  ];
  if (d.task) {
    const { title, owner, due_on, done } = d.task;
    facts.push([t("defect.task"), [title, owner, due_on && t("projects.dueOn", { day: day(due_on, "en") }), t(done ? "defect.taskDone" : "defect.taskOpen")].filter(Boolean).join(", ")]);
  }
  return (
    <Page
      title={d.title}
      actions={
        d.may_edit && (
          <div className="flex flex-wrap gap-3">
            {d.may_plan && <Button onClick={() => setOpen("plan")}>{t("defect.plan")}</Button>}
            <Button onClick={() => setOpen("severity")}>{t("defect.severityChange")}</Button>
          </div>
        )
      }
    >
      <p>
        <Link to={`/projects/${d.project_id}/items/${d.deliverable_id}/tests`}>{t("quality.named", { name: d.deliverable })}</Link>
      </p>
      <Panel title={t("defect.about")}>
        <div className="flex flex-wrap gap-2">
          <SeverityTag of={d.severity} />
          <StateTag of={d} />
        </div>
        {d.state !== "closed" && (d.severity === "critical" || d.severity === "major") && <p className="font-semibold">{t("defect.blocks")}</p>}
        <p className="max-w-prose whitespace-pre-line">{d.body}</p>
        <Facts rows={facts} />
        {d.pictures.length > 0 && (
          <ul className="grid gap-3 sm:grid-cols-2">
            {d.pictures.map((url, i) => (
              <li key={i}>
                <a href={url} target="_blank" rel="noopener noreferrer">
                  <img src={url} alt={t("defect.picture", { n: i + 1 })} className="h-auto max-w-full border border-line" />
                </a>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Next of={d} />
      <History of={d} />
      {open === "severity" && <SeverityDialog of={d} onClose={() => setOpen(null)} />}
      {open === "plan" && <PlanDialog of={d} onClose={() => setOpen(null)} />}
    </Page>
  );
}
