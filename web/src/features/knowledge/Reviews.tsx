import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { ErrorNotice, Loading, Notice, Page, Panel, Table } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useKeys } from "./data";
import { LanguageName, RiskTag } from "./parts";

export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const list = useQuery({
    queryKey: key("reviews"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/reviews", { signal })),
  });
  return (
    <Page title={t("review.title")}>
      <Panel>
        <p>{t("review.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("review.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("review.title")}
            rows={list.data}
            rowKey={(r) => r.translation_id ?? r.version_id}
            columns={[
              {
                label: t("guides.name"),
                cell: (r) => <Link to={r.translation_id ? `/translations/${r.translation_id}` : `/versions/${r.version_id}`}>{r.title}</Link>,
              },
              { label: t("review.what"), cell: (r) => named(t, "task", r.kind) },
              { label: t("people.language"), cell: (r) => <LanguageName code={r.language} /> },
              { label: t("version.risk"), cell: (r) => <RiskTag risk={r.risk} /> },
              { label: t("version.other"), cell: (r) => r.number },
              { label: t("review.since"), cell: (r) => dateTime(r.since, "en") },
            ]}
          />
        )}
      </Panel>
    </Page>
  );
}
