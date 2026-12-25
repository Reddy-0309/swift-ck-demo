import { useMutation, useQuery } from "@tanstack/react-query";
import { type ReactNode, type SubmitEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Tag, TextArea } from "@/design/ui";
import { Facts } from "@/features/billing/Paper";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime, day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Kind, Plan, TicketState } from "./parts";
import { StaffReply, Work } from "./Work";

type Shown = Schemas["ClientTicket"] | Schemas["StaffTicket"];

function Change({ of }: { of: NonNullable<Shown["change"]> }) {
  const { t } = useI18n();
  const { can } = useMe();
  const name = t("ticket.change", { code: of.code });
  const to = can("review.comment") ? `/reviews/projects/${of.project_id}` : can("project.manage") ? `/projects/${of.project_id}` : null;
  const state = t(`ticket.changeState.${of.state as "asked" | "estimated" | "approved" | "declined" | "started" | "done"}`);
  return (
    <Notice>
      {to ? <Link to={to}>{name}</Link> : name}: {state}
    </Notice>
  );
}

function About({ ticket, extra, actions }: { ticket: Shown; extra: [string, ReactNode][]; actions?: ReactNode }) {
  const { t } = useI18n();
  return (
    <Panel title={t("ticket.about")}>
      <div className="flex flex-wrap gap-2">
        <Kind of={ticket.kind} />
        <TicketState of={ticket.state} />
        <Tag kind={ticket.cover === "outside" ? "strong" : "plain"}>
          <Plan of={ticket.cover} />
        </Tag>
      </div>
      <p className="max-w-prose whitespace-pre-line">{ticket.body}</p>
      <Facts
        rows={[
          [t("tickets.number"), <bdi key="c">{ticket.code}</bdi>],
          [t("ticket.work"), ticket.work ?? t("tickets.noWork")],
          [t("ticket.raisedBy"), ticket.raised_by ?? t("ticket.somebody")],
          [t("tickets.date"), day(ticket.raised_on, "en")],
          ...(ticket.asked_kind === ticket.kind ? [] : ([[t("ticket.asked"), t(`ticket.short.${ticket.asked_kind}`)]] as [string, ReactNode][])),
          ...(ticket.hours > 0 ? ([[t("ticket.hours"), ticket.hours]] as [string, ReactNode][]) : []),
          ...extra,
        ]}
      />
      {ticket.change && <Change of={ticket.change} />}
      {actions}
    </Panel>
  );
}

function Said({ ticket }: { ticket: Shown }) {
  const { t } = useI18n();
  return (
    <Panel title={t("ticket.said")}>
      {ticket.entries.length === 0 && <p>{t("ticket.nothingSaid")}</p>}
      <ol className="grid gap-4">
        {ticket.entries.map((e) => (
          <li key={e.id} className="grid gap-1 border-t border-line pt-3">
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <Tag kind={e.kind === "solved" ? "good" : e.kind === "note" ? "strong" : "plain"}>{t(`ticket.entry.${e.kind}`)}</Tag>
              <span>{e.by ?? t("ticket.somebody")}</span>
              <span className="text-muted">{dateTime(e.at, "en")}</span>
            </p>
            <p className="max-w-prose whitespace-pre-line">{e.kind === "checked" ? <Plan of={e.text as Shown["cover"]} /> : e.text}</p>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function ClientReply({ ticket }: { ticket: Schemas["ClientTicket"] }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const send = useMutation({
    mutationFn: (text: string) => unwrap(client.POST("/api/client/tickets/{ticket_id}/replies", { params: { path: { ticket_id: ticket.id } }, body: { text } })),
    onSuccess: refresh,
  });
  if (!ticket.may_reply) return <Notice>{t("ticket.closed")}</Notice>;
  return (
    <Panel title={t("ticket.reply")}>
      <form
        key={ticket.entries.length}
        className="grid max-w-prose gap-3"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          send.mutate(formValues(e.currentTarget)["text"] ?? "");
        }}
      >
        <TextArea name="text" label={t("ticket.reply")} hint={ticket.state === "solved" ? t("ticket.reopens") : undefined} rows={4} maxLength={2000} required />
        <ErrorNotice error={send.error} />
        <div>
          <Button type="submit" kind="primary" busy={send.isPending}>
            {t("ticket.replySend")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function ForStaff({ id }: { id: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const found = useQuery({
    queryKey: key("tickets", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/support/tickets/{ticket_id}", { params: { path: { ticket_id: id } }, signal })),
  });
  if (found.error) return <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />;
  if (!found.data) return <Loading />;
  const left = found.data.hours_left;
  return (
    <Page title={found.data.title}>
      <About ticket={found.data} extra={left === null ? [] : [[t("ticket.hoursLeft"), left]]} actions={<Work ticket={found.data} />} />
      <Said ticket={found.data} />
      <StaffReply ticket={found.data} />
    </Page>
  );
}

function ForClient({ id }: { id: string }) {
  const key = useKeys();
  const found = useQuery({
    queryKey: key("tickets", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/client/tickets/{ticket_id}", { params: { path: { ticket_id: id } }, signal })),
  });
  if (found.error) return <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />;
  if (!found.data) return <Loading />;
  return (
    <Page title={found.data.title}>
      <About ticket={found.data} extra={[]} />
      <Said ticket={found.data} />
      <ClientReply ticket={found.data} />
    </Page>
  );
}

export function Component() {
  const { ticketId = "" } = useParams();
  const { can } = useMe();
  return can("ticket.manage") ? <ForStaff id={ticketId} /> : <ForClient id={ticketId} />;
}
