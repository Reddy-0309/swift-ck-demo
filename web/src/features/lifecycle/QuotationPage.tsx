import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Page, Panel, Table, TextArea } from "@/design/ui";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime, day, money } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useQuotation, type Quotation } from "./data";
import { Orders, PlaceOrder } from "./Orders";
import { QuotationForm } from "./QuotationForm";
import { State } from "./Quotations";

const at = (id: string) => ({ params: { path: { quotation_id: id } } });

function Offer({ quote }: { quote: Quotation }) {
  const { t } = useI18n();
  const terms: [string, string][] = [
    [t("quote.validUntil"), day(quote.valid_until, "en")],
    [t("quote.paymentDays"), t("quote.days", { n: quote.payment_days })],
    [t("quote.warranty"), t("quote.days", { n: quote.warranty_days })],
    [
      t("quote.amc"),
      quote.amc_rate === null || quote.amc_amount === null ? t("quote.noAmc") : t("quote.amcShown", { rate: quote.amc_rate / 100, amount: money(quote.amc_amount), hours: quote.amc_hours }),
    ],
  ];
  return (
    <>
      <Panel title={quote.title}>
        <p className="max-w-prose whitespace-pre-line">{quote.scope}</p>
      </Panel>
      <Panel title={t("quote.lines")}>
        <Table
          caption={t("quote.lines")}
          rows={quote.lines.map((x, n) => ({ ...x, n }))}
          rowKey={(x) => x.n}
          columns={[
            { label: t("quote.item"), cell: (x) => x.text },
            { label: t("quote.quantity"), cell: (x) => `${x.quantity} ${x.unit}` },
            { label: t("quote.price"), cell: (x) => <bdi>{money(x.price)}</bdi> },
            { label: t("quote.amount"), cell: (x) => <bdi>{money(x.amount)}</bdi> },
          ]}
        />
        <p className="font-semibold">
          {t("quote.total")}: <bdi>{money(quote.total)}</bdi>
        </p>
      </Panel>
      <Panel title={t("quote.steps")}>
        <Table
          caption={t("quote.steps")}
          rows={quote.milestones.map((x, n) => ({ ...x, n }))}
          rowKey={(x) => x.n}
          columns={[
            { label: t("quote.step"), cell: (x) => x.title },
            { label: t("quote.percent"), cell: (x) => `${x.percent}%` },
            { label: t("quote.amount"), cell: (x) => <bdi>{money(x.amount)}</bdi> },
          ]}
        />
      </Panel>
      <Panel title={t("quote.terms")}>
        <dl className="grid gap-3 sm:grid-cols-2">
          {terms.map(([name, value]) => (
            <div key={name}>
              <dt className="font-semibold">{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
          {quote.sha256 && (
            <div className="sm:col-span-2">
              <dt className="font-semibold">{t("quote.fingerprint")}</dt>
              <dd>
                <bdi className="break-all font-mono text-sm">{quote.sha256}</bdi>
              </dd>
            </div>
          )}
        </dl>
      </Panel>
    </>
  );
}

/** What Swift can do with it: a draft can change, a sent offer can only be withdrawn or copied. */
function Manage({ quote }: { quote: Quotation }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const refresh = useRefresh();
  const [open, setOpen] = useState<"edit" | "withdraw" | null>(null);
  const act = useMutation({
    mutationFn: (what: () => Promise<unknown>) => what(),
    onSuccess: async () => {
      setOpen(null);
      await refresh();
    },
  });
  const { id, row_version } = quote;
  const draft = quote.state === "draft";
  return (
    <div className="no-print grid gap-3">
      {open === null && <ErrorNotice error={act.error} />}
      {draft && <p>{t("quote.sendHelp")}</p>}
      <div className="flex flex-wrap gap-2">
        {draft && (
          <>
            <Button kind="primary" busy={act.isPending} onClick={() => act.mutate(() => unwrap(client.POST("/api/quotations/{quotation_id}/send", { ...at(id), body: { row_version } })))}>
              {t("quote.send")}
            </Button>
            <Button onClick={() => setOpen("edit")}>{t("quote.edit")}</Button>
          </>
        )}
        <Button
          busy={act.isPending}
          onClick={() =>
            act.mutate(async () => {
              const made = await unwrap(client.POST("/api/quotations/{quotation_id}/copy", at(id)));
              await navigate(`/quotations/${made.id}`);
            })
          }
        >
          {t("quote.copy")}
        </Button>
        {draft && (
          <Button
            busy={act.isPending}
            onClick={() =>
              act.mutate(async () => {
                await unwrap(client.DELETE("/api/quotations/{quotation_id}", { params: { path: { quotation_id: id }, query: { row_version } } }));
                await navigate("/quotations");
              })
            }
          >
            {t("quote.drop")}
          </Button>
        )}
        {quote.state === "sent" && open === null && <Button onClick={() => setOpen("withdraw")}>{t("quote.withdraw")}</Button>}
      </div>
      {open === "withdraw" && (
        <form
          className="grid max-w-prose gap-3"
          onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
            e.preventDefault();
            const reason = formValues(e.currentTarget)["reason"] ?? "";
            act.mutate(() => unwrap(client.POST("/api/quotations/{quotation_id}/withdraw", { ...at(id), body: { reason } })));
          }}
        >
          <TextArea name="reason" label={t("quote.reason")} minLength={2} maxLength={1000} required />
          <ErrorNotice error={act.error} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" kind="danger" busy={act.isPending}>
              {t("quote.withdraw")}
            </Button>
            <Button onClick={() => setOpen(null)}>{t("app.close")}</Button>
          </div>
        </form>
      )}
      {open === "edit" && (
        <QuotationForm
          quote={quote}
          busy={act.isPending}
          error={act.error}
          onSave={(body) => act.mutate(() => unwrap(client.PUT("/api/quotations/{quotation_id}", { ...at(id), body: { ...body, row_version } })))}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}

function Answer({ quote, sha256 }: { quote: Quotation; sha256: string }) {
  const { t } = useI18n();
  const { me } = useMe();
  const refresh = useRefresh();
  const decide = useConfirmed(
    (body: Schemas["QuotationDecision"]) => unwrap(client.POST("/api/quotations/{quotation_id}/decide", { ...at(quote.id), body })),
    () => void refresh(),
  );
  return (
    <Panel title={t("quote.answer")}>
      <form
        className="grid max-w-prose gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          decide.mutate({ sha256, accept: false, reason: formValues(e.currentTarget)["reason"] ?? "" });
        }}
      >
        <p>{t("quote.answerHelp", { name: me.display_name })}</p>
        <TextArea name="reason" label={t("quote.reason")} hint={t("quote.declineHint")} maxLength={1000} />
        <ErrorNotice error={decide.error} />
        <div className="flex flex-wrap gap-2">
          <Button kind="primary" busy={decide.isPending} onClick={() => decide.mutate({ sha256, accept: true, reason: "" })}>
            {t("quote.accept")}
          </Button>
          <Button type="submit" busy={decide.isPending}>
            {t("quote.decline")}
          </Button>
        </div>
      </form>
      {decide.dialog}
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { quotationId = "" } = useParams();
  const found = useQuotation(quotationId);
  const quote = found.data;
  const decided = quote?.decided_at && { state: t(`quote.state.${quote.state}`), name: quote.decided_by_name, when: dateTime(quote.decided_at, "en") };
  return (
    <Page title={quote ? (quote.code ?? t("quote.draft")) : t("nav.quotations")} actions={quote && <Button onClick={() => print()}>{t("quote.print")}</Button>}>
      <p className="no-print">
        <Link to="/quotations">{t("quote.all")}</Link>
      </p>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {quote && (
        <>
          <div>
            <State quote={quote} />
            {decided && <p className="mt-2">{t(decided.name ? "quote.decided" : "quote.closed", decided)}</p>}
            {quote.reason && <p className="mt-2 border-s-4 border-control ps-3">{quote.reason}</p>}
          </div>
          {can("quote.manage") && <Manage quote={quote} />}
          <Offer quote={quote} />
          {quote.orders.length > 0 && <Orders quote={quote} />}
          <div className="no-print grid gap-5">
            {quote.may_decide && quote.sha256 && <Answer key={quote.sha256} quote={quote} sha256={quote.sha256} />}
            {quote.may_order && <PlaceOrder quote={quote} />}
          </div>
        </>
      )}
    </Page>
  );
}
