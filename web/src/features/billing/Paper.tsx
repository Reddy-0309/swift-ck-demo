import type { ReactNode } from "react";
import { Panel, Table } from "@/design/ui";
import type { Schemas } from "@/lib/api";
import { day, money } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Printed = Omit<Schemas["InvoicePreview"], "fingerprint" | "payment_days">;

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-3 sm:grid-cols-2">
      {rows.map(([name, value]) => (
        <div key={name}>
          <dt className="font-semibold">{name}</dt>
          <dd className="break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Party({ title, who, state }: { title: string; who: Schemas["Buyer"]; state: string }) {
  const { t } = useI18n();
  return (
    <div>
      <h2>{title}</h2>
      <p className="font-semibold">{who.legal_name}</p>
      <p>{who.address}</p>
      <p>{state}</p>
      <p>
        {t("paper.gstin")}: <bdi>{who.gstin ?? t("paper.unregistered")}</bdi>
      </p>
    </div>
  );
}

export function useBankRows() {
  const { t } = useI18n();
  return (bank: Schemas["Bank"]): [string, ReactNode][] => [
    [t("paper.holder"), bank.holder],
    [t("paper.bankName"), bank.name],
    [t("paper.account"), <bdi key="a">{bank.account}</bdi>],
    [t("paper.ifsc"), <bdi key="i">{bank.ifsc}</bdi>],
  ];
}

/** What is printed, before and after it is issued. */
export function Paper({ paper, extra = [] }: { paper: Printed; extra?: [string, ReactNode][] }) {
  const { t } = useI18n();
  const bank = useBankRows();
  const taxes: [string, number, number][] =
    paper.seller.state === paper.buyer.state
      ? [
          ["CGST", paper.rate / 200, paper.cgst],
          [paper.state_tax, paper.rate / 200, paper.sgst],
        ]
      : [["IGST", paper.rate / 100, paper.igst]];
  const sums: [string, number][] = [
    [t("paper.taxable"), paper.taxable],
    ...taxes.map(([name, rate, x]): [string, number] => [t("paper.tax", { name, rate }), x]),
    [t("paper.total"), paper.total],
  ];
  const facts: [string, ReactNode][] = [
    [t("paper.for"), paper.description],
    ...(paper.period_start && paper.period_end
      ? [[t("paper.period"), t("paper.periodShown", { start: day(paper.period_start, "en"), end: day(paper.period_end, "en") })] as [string, ReactNode]]
      : []),
    [t("paper.sac"), <bdi key="s">{paper.sac}</bdi>],
    [t("paper.order"), <bdi key="o">{paper.order_reference}</bdi>],
    [t("paper.quotation"), <bdi key="q">{paper.quotation}</bdi>],
    [t("paper.place"), paper.place_of_supply],
    ...extra,
  ];
  return (
    <>
      <Panel>
        <div className="grid gap-5 sm:grid-cols-2">
          <Party title={t("paper.from")} who={paper.seller} state={paper.seller_state} />
          <Party title={t("paper.to")} who={paper.buyer} state={paper.place_of_supply} />
        </div>
      </Panel>
      <Panel title={t("paper.service")}>
        <Facts rows={facts} />
        <Table
          caption={t("paper.sums")}
          rows={sums}
          rowKey={([name]) => name}
          columns={[
            { label: t("paper.line"), cell: ([name]) => name },
            { label: t("paper.amount"), cell: ([, x]) => <bdi className="tabular-nums">{money(x)}</bdi> },
          ]}
        />
      </Panel>
      <Panel title={t("paper.bank")}>
        <Facts rows={bank(paper.seller.bank)} />
      </Panel>
    </>
  );
}
