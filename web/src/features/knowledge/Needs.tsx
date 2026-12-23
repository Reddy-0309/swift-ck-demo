import { useQuery } from "@tanstack/react-query";
import { ErrorNotice, Loading, Notice, Page, Panel, Table } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useKeys } from "./data";
import { In, LanguageName } from "./parts";

/** What people looked for and did not get. It never says who asked. */
export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const list = useQuery({ queryKey: key("needs"), queryFn: ({ signal }) => unwrap(client.GET("/api/knowledge/needs", { signal })) });
  return (
    <Page title={t("needs.title")}>
      <Panel>
        <p>{t("needs.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("needs.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("needs.title")}
            rows={list.data}
            rowKey={(n) => n.id}
            columns={[
              {
                label: t("needs.asked"),
                cell: (n) => (
                  <>
                    {n.question && <In language={n.language}>{n.question}</In>}
                    {Object.entries(n.context).map(([name, value]) => (
                      <span key={name} className="block">
                        {name.replaceAll("_", " ")}: <bdi>{value}</bdi>
                      </span>
                    ))}
                  </>
                ),
              },
              { label: t("people.language"), cell: (n) => <LanguageName code={n.language} /> },
              { label: t("needs.reason"), cell: (n) => named(t, "needs", n.reason) },
              { label: t("audit.when"), cell: (n) => dateTime(n.at, "en") },
            ]}
          />
        )}
      </Panel>
    </Page>
  );
}
