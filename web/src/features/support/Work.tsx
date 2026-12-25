import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode, type SubmitEvent } from "react";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, TextArea, TextField } from "@/design/ui";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { KINDS } from "./parts";

type Staff = Schemas["StaffTicket"];
type Values = Record<string, string | undefined>;
const at = (id: string) => ({ params: { path: { ticket_id: id } } });

function Step({ title, help, label, save, onClose, children }: {
  title: string;
  help?: string;
  label: string;
  save: (values: Values) => Promise<unknown>;
  onClose: () => void;
  children: ReactNode;
}) {
  const refresh = useRefresh();
  const act = useMutation({
    mutationFn: save,
    onSuccess: async () => {
      await refresh();
      onClose();
    },
  });
  return (
    <Dialog title={title} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          act.mutate(formValues(e.currentTarget));
        }}
      >
        {help && <p>{help}</p>}
        {children}
        <ErrorNotice error={act.error} />
        <div>
          <Button type="submit" kind="primary" busy={act.isPending}>
            {label}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Compare({ ticket, onClose }: { ticket: Staff; onClose: () => void }) {
  const { t } = useI18n();
  const [kind, setKind] = useState<Staff["kind"]>(ticket.kind);
  const save = (v: Values) =>
    unwrap(client.POST("/api/support/tickets/{ticket_id}/check", { ...at(ticket.id), body: { kind, hours: Number(v["hours"] ?? 0), row_version: ticket.row_version } }));
  return (
    <Step title={t("ticket.check")} help={t("ticket.checkHelp")} label={t("ticket.check")} save={save} onClose={onClose}>
      <SelectField label={t("tickets.kindAsk")} value={kind} onChange={(e) => setKind(e.target.value as Staff["kind"])}>
        {KINDS.map((k) => (
          <option key={k} value={k}>
            {t(`ticket.kind.${k}`)}
          </option>
        ))}
      </SelectField>
      {kind === "change" && (
        <>
          {ticket.hours_left !== null && (
            <p>
              {t("ticket.hoursLeft")}: {ticket.hours_left}
            </p>
          )}
          <TextField name="hours" type="number" min="0.25" max="2000" step="0.25" label={t("ticket.hours")} defaultValue={ticket.hours || ""} required />
        </>
      )}
    </Step>
  );
}

function Move({ ticket, onClose }: { ticket: Staff; onClose: () => void }) {
  const { t } = useI18n();
  const key = useKeys();
  const found = useQuery({ queryKey: key("support-projects"), queryFn: ({ signal }) => unwrap(client.GET("/api/support/projects", { signal })) });
  if (!found.data || found.data.length === 0)
    return (
      <Dialog title={t("ticket.move")} onClose={onClose}>
        {found.isPending && <Loading />}
        <ErrorNotice error={found.error} />
        {found.data && <Notice>{t("ticket.noProject")}</Notice>}
      </Dialog>
    );
  const save = (v: Values) =>
    unwrap(
      client.POST("/api/support/tickets/{ticket_id}/change", {
        ...at(ticket.id),
        body: { project_id: v["project"] ?? "", hours: Number(v["hours"]), days: Number(v["days"]), note: v["note"] ?? "", row_version: ticket.row_version },
      }),
    );
  return (
    <Step title={t("ticket.move")} help={t("ticket.moveHelp")} label={t("ticket.moveDo")} save={save} onClose={onClose}>
      <SelectField name="project" label={t("ticket.moveProject")}>
        {found.data.map((p) => (
          <option key={p.id} value={p.id}>
            {p.title}
          </option>
        ))}
      </SelectField>
      <TextField name="hours" type="number" min="0.25" max="10000" step="0.25" label={t("ticket.moveHours")} defaultValue={ticket.hours || ""} required />
      <TextField name="days" type="number" min="0" max="400" label={t("ticket.moveDays")} defaultValue={0} required />
      <TextArea name="note" label={t("ticket.moveNote")} maxLength={2000} />
    </Step>
  );
}

/** What Swift can do with a ticket that is not finished. */
export function Work({ ticket }: { ticket: Staff }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<"check" | "solve" | "move" | null>(null);
  const close = () => setOpen(null);
  if (ticket.state === "solved" || ticket.state === "moved") return null;
  const solve = (v: Values) =>
    unwrap(client.POST("/api/support/tickets/{ticket_id}/solve", { ...at(ticket.id), body: { text: v["text"] ?? "", row_version: ticket.row_version } }));
  return (
    <div className="flex flex-wrap gap-2">
      <Button kind={ticket.cover ? "plain" : "primary"} onClick={() => setOpen("check")}>
        {t("ticket.check")}
      </Button>
      {ticket.cover === "outside" && (
        <Button kind="primary" onClick={() => setOpen("move")}>
          {t("ticket.moveDo")}
        </Button>
      )}
      {ticket.cover && <Button onClick={() => setOpen("solve")}>{t("ticket.solve")}</Button>}
      {open === "check" && <Compare ticket={ticket} onClose={close} />}
      {open === "move" && <Move ticket={ticket} onClose={close} />}
      {open === "solve" && (
        <Step title={t("ticket.solve")} label={t("ticket.solveDo")} save={solve} onClose={close}>
          <TextArea name="text" label={t("ticket.solveText")} rows={4} maxLength={2000} required />
        </Step>
      )}
    </div>
  );
}

export function StaffReply({ ticket }: { ticket: Staff }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const [note, setNote] = useState(false);
  const closed = ticket.state === "solved" || ticket.state === "moved";
  const send = useMutation({
    mutationFn: (body: Schemas["StaffReply"]) => unwrap(client.POST("/api/support/tickets/{ticket_id}/replies", { ...at(ticket.id), body })),
    onSuccess: refresh,
  });
  const internal = note || closed;
  return (
    <Panel title={t("ticket.reply")}>
      <form
        key={ticket.entries.length}
        className="grid max-w-prose gap-3"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          send.mutate({ text: v["text"] ?? "", note: internal, waiting: !internal && v["waiting"] === "on" });
        }}
      >
        <TextArea name="text" label={t("ticket.reply")} rows={4} maxLength={2000} required />
        <Check label={t("ticket.replyNote")} checked={internal} disabled={closed} onChange={(e) => setNote(e.target.checked)} />
        {!internal && <Check name="waiting" label={t("ticket.replyWaiting")} />}
        <ErrorNotice error={send.error} />
        <div>
          <Button type="submit" busy={send.isPending}>
            {t("ticket.replySend")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}
