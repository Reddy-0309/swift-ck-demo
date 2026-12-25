import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { useMe } from "@/app/session";
import { ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day, money } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { ToInvoice } from "./Issue";
import { Profile } from "./Profile";

const KIND = { open: "strong", overdue: "bad", paid: "good", credited: "plain" } as const;

export function Status({ of }: { of: Pick<Schemas["InvoiceListed"], "status" | "days_late"> }) {
  const { t } = useI18n();
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Tag kind={KIND[of.status]}>{t(`invoice.status.${of.status}`)}</Tag>
      {of.days_late > 0 && <span>{t("invoice.late", { n: of.days_late })}</span>}
    </span>
  );
}

function ForFinance() {
  const key = useKeys();
  const found = useQuery({ queryKey: key("to-invoice"), queryFn: ({ signal }) => unwrap(client.GET("/api/invoices/open", { signal })) });
  return (
    <>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data && <ToInvoice found={found.data} />}
      <Profile />
    </>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const found = useQuery({ queryKey: key("invoices"), queryFn: ({ signal }) => unwrap(client.GET("/api/invoices", { signal })) });
  return (
    <Page title={t("nav.invoices")}>
      <p className="max-w-prose">{t("invoice.help")}</p>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data?.length === 0 && <Notice>{t("invoice.none")}</Notice>}
      {found.data && found.data.length > 0 && (
        <Panel>
          <Table
            caption={t("nav.invoices")}
            rows={found.data}
            rowKey={(x) => x.id}
            columns={[
              {
                label: t("invoice.number"),
                cell: (x) => (
                  <>
                    <Link to={`/invoices/${x.id}`}>
                      <bdi>{x.code}</bdi>
                    </Link>
                    <span className="block text-sm text-muted">{x.description}</span>
                  </>
                ),
              },
              { label: t("invoice.date"), cell: (x) => day(x.issued_on, "en") },
              { label: t("invoice.due"), cell: (x) => day(x.due_on, "en") },
              { label: t("invoice.total"), cell: (x) => <bdi className="tabular-nums">{money(x.total)}</bdi> },
              { label: t("invoice.open"), cell: (x) => <bdi className="tabular-nums">{money(x.outstanding)}</bdi> },
              { label: t("invoice.state"), cell: (x) => <Status of={x} /> },
            ]}
          />
        </Panel>
      )}
      {can("invoice.manage") && <ForFinance />}
    </Page>
  );
}
