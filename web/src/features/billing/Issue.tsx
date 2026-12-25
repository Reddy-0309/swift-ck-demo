import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useNavigate } from "react-router";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, Table, TextField } from "@/design/ui";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { money } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Paper } from "./Paper";

type Billable = Schemas["Billable"];

/** First the start of the maintenance if nobody gave it yet, then the paper, then the number. */
function Prepare({ of, name, onClose }: { of: Billable; name: string; onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const refresh = useRefresh();
  const asked = of.kind === "amc" && of.period_start === null;
  const [start, setStart] = useState<string | null>(null);
  const ask: Schemas["InvoiceAsk"] = { order_id: of.order_id, kind: of.kind, step: of.step, period_start: start };
  const seen = useQuery({
    // Outside the other keys: issuing refreshes those, and must not ask for this paper again.
    queryKey: ["invoice-preview", of.order_id, of.kind, of.step, start],
    queryFn: ({ signal }) => unwrap(client.POST("/api/invoices/preview", { body: ask, signal })),
    enabled: !asked || start !== null,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const issue = useMutation({
    mutationFn: (fingerprint: string) => unwrap(client.POST("/api/invoices", { body: { ...ask, fingerprint } })),
    onSuccess: async ({ id }) => {
      await navigate(`/invoices/${id}`);
      await refresh();
    },
  });
  return (
    <Dialog wide title={t("toInvoice.lookAt", { what: name })} onClose={onClose}>
      <div className="grid gap-4">
        {asked && (
          <form
            className="grid max-w-prose gap-3"
            onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
              e.preventDefault();
              setStart(formValues(e.currentTarget)["start"] || null);
            }}
          >
            <TextField name="start" type="date" label={t("toInvoice.start")} hint={t("toInvoice.startHelp")} required />
            <div>
              <Button type="submit">{t("toInvoice.show")}</Button>
            </div>
          </form>
        )}
        <ErrorNotice error={seen.error} />
        {seen.isLoading && <Loading />}
        {seen.data && (
          <>
            <Notice>{t("toInvoice.check")}</Notice>
            <Paper paper={seen.data} extra={[[t("paper.days"), seen.data.payment_days]]} />
            <ErrorNotice error={issue.error} />
            <div>
              <Button kind="primary" busy={issue.isPending} onClick={() => issue.mutate(seen.data.fingerprint)}>
                {t("toInvoice.issue")}
              </Button>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}

export function ToInvoice({ found }: { found: Schemas["ToInvoice"] }) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState<{ of: Billable; name: string } | null>(null);
  const ready = found.missing.length === 0;
  const nameOf = (x: Billable) => (x.kind === "amc" ? t("toInvoice.amc", { n: x.step }) : x.title);
  return (
    <Panel title={t("toInvoice.title")}>
      <p>{t("toInvoice.help")}</p>
      {found.missing.map((x) => (
        <Notice key={x}>{t(x === "settings_missing" ? "toInvoice.settings_missing" : "toInvoice.profile_missing")}</Notice>
      ))}
      {found.orders.length === 0 && <p>{t("toInvoice.none")}</p>}
      {found.orders.map((order) => (
        <div key={order.quotation} className="grid gap-3">
          <h3>{t("toInvoice.order", { title: order.title, reference: order.reference })}</h3>
          <Table
            caption={t("toInvoice.order", { title: order.title, reference: order.reference })}
            rows={order.open}
            rowKey={(x) => `${x.kind}-${x.step}`}
            columns={[
              { label: t("toInvoice.what"), cell: nameOf },
              { label: t("toInvoice.amount"), cell: (x) => <bdi className="tabular-nums">{money(x.amount)}</bdi> },
              ...(ready
                ? [
                    {
                      label: t("toInvoice.action"),
                      cell: (x: Billable) => (
                        <Button aria-label={t("toInvoice.lookAt", { what: nameOf(x) })} onClick={() => setChosen({ of: x, name: nameOf(x) })}>
                          {t("toInvoice.look")}
                        </Button>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        </div>
      ))}
      {chosen && <Prepare {...chosen} onClose={() => setChosen(null)} />}
    </Panel>
  );
}
