import { useQuery } from "@tanstack/react-query";
import { ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Row = Schemas["PortfolioClient"];

/** How many there are, and in words how many of them are late. */
function Count({ all, late }: { all: number; late: number }) {
  const { t } = useI18n();
  return (
    <>
      <span className="tabular-nums">{all}</span> {late > 0 && <Tag kind="bad">{t("portfolio.late", { n: late })}</Tag>}
    </>
  );
}

function Percent({ value }: { value: number | null }) {
  const { t } = useI18n();
  return value === null ? <span className="text-muted">{t("portfolio.few")}</span> : <bdi className="tabular-nums">{value}%</bdi>;
}

export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const query = useQuery({ queryKey: key("portfolio"), queryFn: ({ signal }) => unwrap(client.GET("/api/portfolio", { signal })) });
  return (
    <Page title={t("nav.portfolio")}>
      <Panel>
        <p className="max-w-prose">{t("portfolio.help")}</p>
        {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
        {query.isPending && <Loading />}
        {query.data?.length === 0 && <Notice>{t("portfolio.none")}</Notice>}
        {query.data && query.data.length > 0 && (
          <Table
            caption={t("nav.portfolio")}
            rows={query.data}
            rowKey={(c: Row) => c.tenant_id}
            columns={[
              {
                label: t("portfolio.client"),
                cell: (c) => (
                  <>
                    <strong>
                      <bdi>{c.name}</bdi>
                    </strong>{" "}
                    {!c.active && <Tag>{t("portfolio.closed")}</Tag>}
                  </>
                ),
              },
              { label: t("portfolio.guides"), cell: (c) => c.guides_live },
              { label: t("portfolio.courses"), cell: (c) => c.courses_live },
              { label: t("portfolio.finished"), cell: (c) => <Percent value={c.finished_percent} /> },
              { label: t("portfolio.overdue"), cell: (c) => <Percent value={c.overdue_percent} /> },
              { label: t("portfolio.reviews"), cell: (c) => c.reviews_waiting },
              { label: t("portfolio.projects"), cell: (c) => <Count all={c.projects_active} late={c.deliverables_late} /> },
              { label: t("nav.grievances"), cell: (c) => <Count all={c.complaints_open} late={c.complaints_late} /> },
              { label: t("portfolio.privacy"), cell: (c) => <Count all={c.privacy_open} late={c.privacy_late} /> },
            ]}
          />
        )}
      </Panel>
    </Page>
  );
}
