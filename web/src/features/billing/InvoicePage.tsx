import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useParams } from "react-router";
import { useConfirmed } from "@/app/confirm";
import { Button, Dialog, ErrorNotice, Loading, Page, Panel, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day, money, paise } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Status } from "./Invoices";
import { Facts, Paper } from "./Paper";

type Invoice = Schemas["InvoiceOut"];
type Payment = Schemas["PaymentOut"];
const at = (id: string) => ({ params: { path: { invoice_id: id } } });
const making = (x: Invoice) => !x.has_file || (x.credit_code !== null && !x.has_credit_file);

function Files({ invoice }: { invoice: Invoice }) {
  const { t } = useI18n();
  const file = useMutation({
    mutationFn: (credit_note: boolean) =>
      unwrap(client.GET("/api/invoices/{invoice_id}/file", { params: { path: { invoice_id: invoice.id }, query: { credit_note } } })),
    onSuccess: ({ url }) => location.assign(url),
  });
  return (
    <div className="grid gap-3">
      {making(invoice) && <p role="status">{t("paper.making")}</p>}
      <div className="flex flex-wrap gap-2">
        {invoice.has_file && (
          <Button busy={file.isPending} onClick={() => file.mutate(false)}>
            {t("paper.download")}
          </Button>
        )}
        {invoice.has_credit_file && (
          <Button busy={file.isPending} onClick={() => file.mutate(true)}>
            {t("paper.downloadCredit")}
          </Button>
        )}
      </div>
      <ErrorNotice error={file.error} />
    </div>
  );
}

function Strike({ of, onClose }: { of: Payment; onClose: () => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const strike = useMutation({
    mutationFn: (reason: string) =>
      unwrap(client.POST("/api/payments/{payment_id}/void", { params: { path: { payment_id: of.id } }, body: { reason, row_version: of.row_version } })),
    onSuccess: async () => {
      await refresh();
      onClose();
    },
  });
  return (
    <Dialog title={t("payment.strikeOf", { amount: money(of.amount) })} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          strike.mutate(formValues(e.currentTarget)["reason"] ?? "");
        }}
      >
        <p>{t("payment.strikeHelp")}</p>
        <TextArea name="reason" label={t("payment.reason")} minLength={2} maxLength={1000} required />
        <ErrorNotice error={strike.error} />
        <div>
          <Button type="submit" kind="danger" busy={strike.isPending}>
            {t("payment.strike")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Payments({ invoice }: { invoice: Invoice }) {
  const { t } = useI18n();
  const [striking, setStriking] = useState<Payment | null>(null);
  return (
    <Panel title={t("payment.title")}>
      <Facts
        rows={[
          [t("invoice.open"), <bdi key="o">{money(invoice.outstanding)}</bdi>],
          [t("invoice.due"), day(invoice.due_on, "en")],
        ]}
      />
      {invoice.payments.length === 0 && <p>{t("payment.none")}</p>}
      {invoice.payments.length > 0 && (
        <Table
          caption={t("payment.title")}
          rows={invoice.payments}
          rowKey={(x) => x.id}
          columns={[
            { label: t("payment.date"), cell: (x) => day(x.received_on, "en") },
            { label: t("payment.received"), cell: (x) => <bdi className="tabular-nums">{money(x.amount)}</bdi> },
            { label: t("payment.tdsShown"), cell: (x) => <bdi className="tabular-nums">{money(x.tds)}</bdi> },
            { label: t("payment.reference"), cell: (x) => <bdi>{x.reference}</bdi> },
            {
              label: t("payment.state"),
              cell: (x) =>
                x.void_reason ? (
                  t("payment.struck", { reason: x.void_reason })
                ) : (
                  <span className="flex flex-wrap items-center gap-3">
                    <Tag kind="good">{t("payment.counts")}</Tag>
                    {invoice.may_change && (
                      <Button aria-label={t("payment.strikeOf", { amount: money(x.amount) })} onClick={() => setStriking(x)}>
                        {t("payment.strike")}
                      </Button>
                    )}
                  </span>
                ),
            },
          ]}
        />
      )}
      {striking && <Strike of={striking} onClose={() => setStriking(null)} />}
    </Panel>
  );
}

function Record({ invoice }: { invoice: Invoice }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const pay = useMutation({
    mutationFn: (body: Schemas["PaymentIn"]) => unwrap(client.POST("/api/invoices/{invoice_id}/payments", { ...at(invoice.id), body })),
    onSuccess: refresh,
  });
  return (
    <Panel title={t("payment.record")}>
      <form
        // After a payment the form starts again, so the same one is not sent twice by accident.
        key={invoice.payments.length}
        className="grid max-w-prose gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          pay.mutate({ received_on: v["date"] ?? "", amount: paise(v["amount"] ?? ""), tds: paise(v["tds"] || "0"), reference: v["reference"] ?? "" });
        }}
      >
        <TextField name="date" type="date" label={t("payment.date")} required />
        <TextField name="amount" type="number" min="0" step="0.01" label={t("payment.amount")} required />
        <TextField name="tds" type="number" min="0" step="0.01" label={t("payment.tds")} hint={t("payment.tdsHint")} />
        <TextField name="reference" label={t("payment.reference")} maxLength={60} />
        <ErrorNotice error={pay.error} />
        <div>
          <Button type="submit" kind="primary" busy={pay.isPending}>
            {t("payment.save")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function Credit({ invoice }: { invoice: Invoice }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const credit = useConfirmed(
    (reason: string) => unwrap(client.POST("/api/invoices/{invoice_id}/credit", { ...at(invoice.id), body: { reason, row_version: invoice.row_version } })),
    () => void refresh(),
  );
  return (
    <Panel title={t("credit.title")}>
      <form
        className="grid max-w-prose gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          credit.mutate(formValues(e.currentTarget)["reason"] ?? "");
        }}
      >
        <p>{t("credit.help")}</p>
        <TextArea name="reason" label={t("credit.reason")} hint={t("credit.reasonHint")} minLength={2} maxLength={1000} required />
        <ErrorNotice error={credit.error} />
        <div>
          <Button type="submit" kind="danger" busy={credit.isPending}>
            {t("credit.make")}
          </Button>
        </div>
      </form>
      {credit.dialog}
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { invoiceId = "" } = useParams();
  const key = useKeys();
  const found = useQuery({
    queryKey: key("invoices", invoiceId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/invoices/{invoice_id}", { ...at(invoiceId), signal })),
    refetchInterval: ({ state }) => (state.data && making(state.data) ? 3000 : false),
  });
  const invoice = found.data;
  return (
    <Page title={invoice?.code ?? t("nav.invoices")}>
      <p>
        <Link to="/invoices">{t("invoice.all")}</Link>
      </p>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {invoice && (
        <>
          <Status of={invoice} />
          {invoice.credit_code && invoice.credited_on && (
            <p className="border-s-4 border-control ps-3">
              {t("credit.shown", { code: invoice.credit_code, when: day(invoice.credited_on, "en"), reason: invoice.credit_reason })}
            </p>
          )}
          <Files invoice={invoice} />
          <Paper paper={invoice} extra={[[t("invoice.date"), day(invoice.issued_on, "en")]]} />
          <Payments invoice={invoice} />
          {invoice.may_change && invoice.outstanding > 0 && <Record invoice={invoice} />}
          {invoice.may_change && <Credit invoice={invoice} />}
        </>
      )}
    </Page>
  );
}
