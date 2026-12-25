import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Notice, Panel, Table, Tag, TextField } from "@/design/ui";
import { Facts } from "@/features/billing/Paper";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { day, money } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Contract } from "./parts";

function Delivery({ of, onClose }: { of: Contract; onClose: () => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const save = useMutation({
    mutationFn: async (delivered_on: string) => {
      if (of.id === null) await unwrap(client.POST("/api/support/contracts", { body: { order_id: of.order_id, delivered_on } }));
      else {
        const params = { path: { contract_id: of.id } };
        await unwrap(client.PUT("/api/support/contracts/{contract_id}", { params, body: { delivered_on, row_version: of.row_version } }));
      }
    },
    onSuccess: async () => {
      await refresh();
      onClose();
    },
  });
  return (
    <Dialog title={t(of.id ? "care.correctOf" : "care.recordOf", { title: of.title })} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          save.mutate(formValues(e.currentTarget)["day"] ?? "");
        }}
      >
        <TextField name="day" type="date" label={t("care.delivered")} hint={t("care.recordHelp")} defaultValue={of.delivered_on ?? undefined} required />
        <ErrorNotice error={save.error} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

type Next = NonNullable<Contract["next_year"]>;

/** Orders exactly the year that is on the screen. The service refuses any other. */
function OrderYear({ of, next, onClose }: { of: Contract; next: Next; onClose: () => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const order = useConfirmed(
    () =>
      unwrap(
        client.POST("/api/support/contracts/{contract_id}/years", {
          params: { path: { contract_id: of.id ?? "" } },
          body: { number: next.number, starts_on: next.starts_on, amount: next.amount ?? 0 },
        }),
      ),
    () => {
      onClose();
      void refresh();
    },
  );
  return (
    <>
      <Dialog title={t("care.orderYearOf", { title: of.title })} onClose={onClose}>
        <div className="grid gap-4">
          <Facts
            rows={[
              [t("care.period"), t("care.periodShown", { start: day(next.starts_on, "en"), end: day(next.ends_on, "en") })],
              [t("care.price"), <bdi key="p">{money(next.amount ?? 0)}</bdi>],
              [t("quote.amcHours"), next.hours],
            ]}
          />
          <Notice>{t("care.orderHelp")}</Notice>
          <ErrorNotice error={order.error} />
          <div>
            <Button kind="primary" busy={order.isPending} onClick={() => order.mutate(undefined)}>
              {t("care.orderNow")}
            </Button>
          </div>
        </div>
      </Dialog>
      {order.dialog}
    </>
  );
}

function Years({ of }: { of: Contract }) {
  const { t } = useI18n();
  const prices = of.years.some((y) => y.amount !== null);
  return (
    <Table
      caption={t("care.years", { title: of.title })}
      rows={of.years}
      rowKey={(y) => y.number}
      columns={[
        { label: t("care.year"), cell: (y) => y.number },
        { label: t("care.period"), cell: (y) => t("care.periodShown", { start: day(y.starts_on, "en"), end: day(y.ends_on, "en") }) },
        { label: t("care.hours"), cell: (y) => t("care.hoursShown", { used: y.hours_used, all: y.hours }) },
        ...(prices ? [{ label: t("care.price"), cell: (y: Contract["years"][number]) => <bdi className="tabular-nums">{money(y.amount ?? 0)}</bdi> }] : []),
      ]}
    />
  );
}

function One({ of }: { of: Contract }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [open, setOpen] = useState<"delivery" | "year" | null>(null);
  const next = of.next_year;
  const state = of.id === null ? "care.notDelivered" : of.cover ? (`care.${of.cover}` as const) : "care.ended";
  return (
    <Panel title={of.title}>
      <div>
        <Tag kind={of.cover ? "good" : of.id ? "bad" : "plain"}>{t(state)}</Tag>
      </div>
      <Facts
        rows={[
          [t("care.order"), <bdi key="o">{of.reference}</bdi>],
          [t("care.warrantyDays"), t("care.days", { n: of.warranty_days })],
          ...(of.delivered_on && of.covered_until
            ? ([
                [t("care.delivered"), day(of.delivered_on, "en")],
                [t(of.cover ? "care.until" : "care.wasUntil"), day(of.covered_until, "en")],
              ] as [string, string][])
            : []),
        ]}
      />
      {of.id && !of.cover && <Notice>{t("care.paused")}</Notice>}
      {of.years.length > 0 && <Years of={of} />}
      {next && <p>{t("care.next", { start: day(next.starts_on, "en"), end: day(next.ends_on, "en"), hours: next.hours })}</p>}
      {of.id && !of.offered && <p>{t("care.notOffered")}</p>}
      <div className="flex flex-wrap gap-2">
        {can("ticket.manage") && of.years.length === 0 && (
          <Button aria-label={t(of.id ? "care.correctOf" : "care.recordOf", { title: of.title })} onClick={() => setOpen("delivery")}>
            {t(of.id ? "care.correct" : "care.record")}
          </Button>
        )}
        {can("order.place") && next && (
          <Button kind="primary" aria-label={t("care.orderYearOf", { title: of.title })} onClick={() => setOpen("year")}>
            {t("care.orderYear")}
          </Button>
        )}
      </div>
      {open === "delivery" && <Delivery of={of} onClose={() => setOpen(null)} />}
      {open === "year" && next && <OrderYear of={of} next={next} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

export function Contracts({ found }: { found: Contract[] }) {
  const { t } = useI18n();
  return (
    <>
      <p className="max-w-prose">{t("care.help")}</p>
      {found.length === 0 && <Notice>{t("care.none")}</Notice>}
      {found.map((c) => (
        <One key={c.order_id} of={c} />
      ))}
    </>
  );
}
