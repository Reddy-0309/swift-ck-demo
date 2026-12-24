import { useQuery } from "@tanstack/react-query";
import { ErrorNotice, Loading, Notice, Panel, Table } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useKeys } from "./data";

/** After a mistake in an approved guide: whom to call. Opening this is recorded. */
export function Reach({ versionId }: { versionId: string }) {
  const { t, language } = useI18n();
  const key = useKeys();
  const reach = useQuery({
    queryKey: key("reach", versionId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/versions/{version_id}/reach", { params: { path: { version_id: versionId } }, signal })),
  });
  if (reach.error) return <ErrorNotice error={reach.error} onRetry={() => void reach.refetch()} />;
  if (reach.isPending) return <Loading />;
  const { readers, phones } = reach.data;
  return (
    <div className="grid gap-4">
      <p>{t("reach.help")}</p>
      <Panel title={t("reach.phones")}>
        {phones.length === 0 ? (
          <p>{t("reach.noPhones")}</p>
        ) : (
          <Table
            caption={t("reach.phones")}
            rows={phones.map((p, i) => ({ ...p, id: i }))}
            rowKey={(p) => String(p.id)}
            columns={[
              { label: t("reach.name"), cell: (p) => <bdi>{p.name}</bdi> },
              { label: t("reach.synced"), cell: (p) => dateTime(p.synced_at, language) },
            ]}
          />
        )}
      </Panel>
      <Panel title={t("reach.readers")}>
        {readers.length === 0 ? (
          <Notice>{t("reach.nobody")}</Notice>
        ) : (
          <Table
            caption={t("reach.readers")}
            rows={readers.map((r, i) => ({ ...r, id: i }))}
            rowKey={(r) => String(r.id)}
            columns={[
              { label: t("reach.name"), cell: (r) => (r.name ? <bdi>{r.name}</bdi> : t("reach.unknown")) },
              { label: t("reach.last"), cell: (r) => dateTime(r.last_at, language) },
              { label: t("reach.times"), cell: (r) => r.times },
            ]}
          />
        )}
      </Panel>
    </div>
  );
}
