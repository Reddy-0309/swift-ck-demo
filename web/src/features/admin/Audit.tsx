import { useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Table } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Entry = Schemas["AuditOut"];

/** "user.roles_changed" becomes "User: roles changed". */
function actionName(action: string): string {
  const [subject = "", rest = ""] = action.split(".");
  return `${subject.charAt(0).toUpperCase()}${subject.slice(1)}: ${rest.replaceAll("_", " ")}`;
}

function Details({ entry }: { entry: Entry }) {
  const items = Object.entries(entry.details);
  if (items.length === 0) return null;
  return (
    <ul>
      {items.map(([name, value]) => (
        <li key={name}>
          {name.replaceAll("_", " ")}: <bdi>{Array.isArray(value) ? value.join(", ") : String(value)}</bdi>
        </li>
      ))}
    </ul>
  );
}

export function Component() {
  const { t, language } = useI18n();
  const { org } = useMe();
  const list = useInfiniteQuery({
    queryKey: ["audit", org.id],
    queryFn: ({ pageParam }) =>
      unwrap(client.GET("/api/audit", { params: { query: { limit: 50, ...(pageParam ? { before: pageParam } : {}) } } })),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  const verify = useMutation({ mutationFn: () => unwrap(client.GET("/api/audit/verify")) });
  const rows = list.data?.pages.flatMap((p) => p.items) ?? [];
  const who = (e: Entry) => e.actor_name ?? (e.actor_ref ? t("audit.swift") : t("audit.system"));
  return (
    <Page
      title={t("audit.title")}
      actions={
        <Button busy={verify.isPending} onClick={() => verify.mutate()}>
          {t("audit.check")}
        </Button>
      }
    >
      <p className="max-w-prose">{t("audit.help")}</p>
      <ErrorNotice error={verify.error} />
      {verify.data && (
        <Notice kind={verify.data.ok ? "done" : "error"}>
          {verify.data.ok
            ? t("audit.ok", { entries: verify.data.entries })
            : t("audit.broken", { problem: verify.data.problem ?? "" })}
        </Notice>
      )}
      <Panel>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.isSuccess && rows.length === 0 && <p>{t("audit.none")}</p>}
        {rows.length > 0 && (
          <Table
            caption={t("audit.title")}
            rows={rows}
            rowKey={(e) => e.seq}
            columns={[
              { label: t("audit.when"), cell: (e) => <time dateTime={e.at}>{dateTime(e.at, language)}</time> },
              { label: t("audit.who"), cell: (e) => <bdi>{who(e)}</bdi> },
              { label: t("audit.what"), cell: (e) => actionName(e.action) },
              { label: t("audit.details"), cell: (e) => <Details entry={e} /> },
            ]}
          />
        )}
        {list.hasNextPage && (
          <div>
            <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
              {t("audit.more")}
            </Button>
          </div>
        )}
      </Panel>
    </Page>
  );
}
