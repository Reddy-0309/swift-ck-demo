import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextArea, TextField } from "@/design/ui";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Contracts } from "./Contracts";
import { Kind, KINDS, Plan, TicketState, type Contract } from "./parts";

function NewTicket({ contracts, onClose }: { contracts: Contract[]; onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const refresh = useRefresh();
  const works = contracts.filter((c) => c.id !== null);
  const [work, setWork] = useState((works.find((c) => c.cover) ?? works[0])?.id ?? "");
  const covered = works.some((c) => c.id === work && c.cover);
  const send = useMutation({
    mutationFn: (body: Schemas["TicketIn"]) => unwrap(client.POST("/api/support/tickets", { body })),
    onSuccess: async ({ id }) => {
      await navigate(`/support/tickets/${id}`);
      await refresh();
    },
  });
  return (
    <Dialog title={t("tickets.new")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          send.mutate({ kind: v["kind"] as Schemas["TicketIn"]["kind"], title: v["title"] ?? "", body: v["body"] ?? "", contract_id: work || null });
        }}
      >
        <SelectField label={t("tickets.work")} value={work} onChange={(e) => setWork(e.target.value)}>
          {works.map((c) => (
            <option key={c.order_id} value={c.id ?? ""}>
              {c.title}
            </option>
          ))}
          <option value="">{t("tickets.noWork")}</option>
        </SelectField>
        {!covered && <Notice>{t("tickets.onlyDanger")}</Notice>}
        {/* The key starts the choice again when another work allows other kinds. */}
        <SelectField key={String(covered)} name="kind" label={t("tickets.kindAsk")} defaultValue={covered ? "fault" : "danger"}>
          {(covered ? KINDS : (["danger"] as const)).map((k) => (
            <option key={k} value={k}>
              {t(`ticket.kind.${k}`)}
            </option>
          ))}
        </SelectField>
        <TextField name="title" label={t("tickets.heading")} maxLength={200} required />
        <TextArea name="body" label={t("tickets.body")} hint={t("tickets.bodyHelp")} rows={5} maxLength={4000} required />
        <ErrorNotice error={send.error} />
        <div>
          <Button type="submit" kind="primary" busy={send.isPending}>
            {t("tickets.send")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Tickets({ contracts }: { contracts: Contract[] }) {
  const { t } = useI18n();
  const key = useKeys();
  const [adding, setAdding] = useState(false);
  const found = useQuery({ queryKey: key("tickets"), queryFn: ({ signal }) => unwrap(client.GET("/api/support/tickets", { signal })) });
  return (
    <Panel title={t("tickets.title")}>
      <div>
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("tickets.new")}
        </Button>
      </div>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data?.length === 0 && <p>{t("tickets.none")}</p>}
      {found.data && found.data.length > 0 && (
        <Table
          caption={t("tickets.title")}
          rows={found.data}
          rowKey={(x) => x.id}
          columns={[
            {
              label: t("tickets.number"),
              cell: (x) => (
                <>
                  <Link to={`/support/tickets/${x.id}`}>{x.title}</Link>
                  <span className="block text-sm text-muted">
                    <bdi>{x.code}</bdi>
                  </span>
                </>
              ),
            },
            { label: t("tickets.kind"), cell: (x) => <Kind of={x.kind} /> },
            { label: t("tickets.state"), cell: (x) => <TicketState of={x.state} /> },
            { label: t("tickets.cover"), cell: (x) => <Plan of={x.cover} /> },
            { label: t("tickets.date"), cell: (x) => day(x.raised_on, "en") },
          ]}
        />
      )}
      {adding && <NewTicket contracts={contracts} onClose={() => setAdding(false)} />}
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const found = useQuery({ queryKey: key("care"), queryFn: ({ signal }) => unwrap(client.GET("/api/support/contracts", { signal })) });
  return (
    <Page title={t("nav.support")}>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data && (
        <>
          {(can("ticket.raise") || can("ticket.manage")) && <Tickets contracts={found.data} />}
          <Contracts found={found.data} />
        </>
      )}
    </Page>
  );
}
