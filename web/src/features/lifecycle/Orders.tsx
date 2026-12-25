import { useMutation } from "@tanstack/react-query";
import { type SubmitEvent } from "react";
import { Button, ErrorNotice, Panel, Tag, TextArea, TextField } from "@/design/ui";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime, day, money, paise } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import type { Order, Quotation } from "./data";
import { ORDER_KIND } from "./Quotations";

export function PlaceOrder({ quote }: { quote: Quotation }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const place = useMutation({
    mutationFn: async ({ file, ...body }: Schemas["OrderIn"] & { file: FormDataEntryValue | null }) => {
      const upload_id = file instanceof File && file.size > 0 ? await upload("order", file) : null;
      return unwrap(client.POST("/api/quotations/{quotation_id}/orders", { params: { path: { quotation_id: quote.id } }, body: { ...body, upload_id } }));
    },
    onSuccess: refresh,
  });
  return (
    <Panel title={t("order.place")}>
      <p>{t("order.placeHelp")}</p>
      <form
        className="grid max-w-prose gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const file = new FormData(e.currentTarget).get("file");
          if (!place.isPending) place.mutate({ reference: v["reference"] ?? "", ordered_on: v["date"] ?? "", amount: paise(v["amount"] ?? ""), file });
        }}
      >
        <TextField name="reference" label={t("order.reference")} maxLength={60} required />
        <TextField name="date" type="date" label={t("order.date")} required />
        <TextField name="amount" type="number" min="0.01" step="0.01" label={t("order.amount")} required />
        <TextField name="file" type="file" accept=".pdf,.png,.jpg,.jpeg" label={t("order.file")} hint={t("order.fileHint")} />
        <ErrorNotice error={place.error} />
        <div>
          <Button type="submit" kind="primary" busy={place.isPending}>
            {t("order.place")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function Check({ order, quote }: { order: Order; quote: Quotation }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const check = useMutation({
    mutationFn: (body: Schemas["OrderCheck"]) => unwrap(client.POST("/api/orders/{order_id}/check", { params: { path: { order_id: order.id } }, body })),
    onSuccess: refresh,
  });
  const gap = Math.abs(order.amount - quote.total);
  return (
    <form
      className="grid max-w-prose gap-4 border-t border-line pt-4"
      onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
        e.preventDefault();
        check.mutate({ verified: false, reason: formValues(e.currentTarget)["reason"] ?? "", row_version: order.row_version });
      }}
    >
      <h3>{t("order.check")}</h3>
      <p>{gap ? t("order.differs", { amount: money(gap) }) : t("order.matches")}</p>
      <TextArea name="reason" label={t("quote.reason")} hint={t("order.returnHint")} maxLength={1000} />
      <ErrorNotice error={check.error} />
      <div className="flex flex-wrap gap-2">
        {gap === 0 && (
          <Button kind="primary" busy={check.isPending} onClick={() => check.mutate({ verified: true, reason: "", row_version: order.row_version })}>
            {t("order.verify")}
          </Button>
        )}
        <Button type="submit" busy={check.isPending}>
          {t("order.return")}
        </Button>
      </div>
    </form>
  );
}

function OpenFile({ id }: { id: string }) {
  const { t } = useI18n();
  const file = useMutation({
    mutationFn: () => unwrap(client.GET("/api/orders/{order_id}/file", { params: { path: { order_id: id } } })),
    onSuccess: ({ url }) => location.assign(url),
  });
  return (
    <div className="no-print">
      <Button busy={file.isPending} onClick={() => file.mutate()}>
        {t("order.open")}
      </Button>
      <ErrorNotice error={file.error} />
    </div>
  );
}

export function Orders({ quote }: { quote: Quotation }) {
  const { t } = useI18n();
  return (
    <Panel title={t("quote.order")}>
      <ul className="grid gap-5">
        {quote.orders.map((o) => (
          <li key={o.id} className="grid gap-3">
            <p className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <bdi className="font-semibold">{o.reference}</bdi>
              <span>{day(o.ordered_on, "en")}</span>
              <bdi>{money(o.amount)}</bdi>
              <Tag kind={ORDER_KIND[o.state]}>{t(`order.state.${o.state}`)}</Tag>
            </p>
            <p className="text-sm text-muted">
              {t("order.by", { name: o.placed_by ?? t("order.somebody") })}
              {o.checked_at && `. ${t("order.checkedOn", { state: t(`order.state.${o.state}`), when: dateTime(o.checked_at, "en") })}`}
            </p>
            {o.reason && <p className="border-s-4 border-control ps-3">{o.reason}</p>}
            {o.has_file && <OpenFile id={o.id} />}
            {o.may_check && <Check order={o} quote={quote} />}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
