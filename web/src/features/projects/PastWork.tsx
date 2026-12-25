import { useQuery } from "@tanstack/react-query";
import { type SyntheticEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { Button, ErrorNotice, Loading, Page, Panel, Tag, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Hit = Schemas["PastWorkHit"];

function address(x: Hit): string | null {
  if (!x.project_id) return null;
  if (x.kind === "deliverable") return `/projects/${x.project_id}/items/${x.id}`;
  if (x.kind === "storyboard" || x.kind === "build") return `/builds/${x.id}`;
  if (x.kind === "defect") return `/defects/${x.id}`;
  return `/projects/${x.project_id}?view=${x.kind === "meeting" ? "meetings" : "lessons"}`;
}

export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const navigate = useNavigate();
  const withdraw = useChange<unknown>();
  // Kept with this entry of the history, so that "back" finds the search again. It is not part of
  // the address, because addresses end up in logs.
  const state: unknown = useLocation().state;
  const text = state && typeof state === "object" && "words" in state && typeof state.words === "string" ? state.words : "";
  const found = useQuery({
    queryKey: key("past-work", text),
    queryFn: ({ signal }) => unwrap(client.POST("/api/past-work", { body: { text }, signal })),
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    void navigate(".", { replace: true, state: { words: (formValues(e.currentTarget)["words"] ?? "").trim() } });
  };
  return (
    <Page title={t("nav.pastWork")}>
      <p className="max-w-prose">{t("past.help")}</p>
      <form role="search" className="grid max-w-prose gap-4" onSubmit={submit}>
        <TextField key={text} name="words" type="search" label={t("past.words")} hint={t("past.wordsHint")} defaultValue={text} maxLength={200} />
        <div>
          <Button type="submit" kind="primary" busy={found.isFetching}>
            {t("past.search")}
          </Button>
        </div>
      </form>
      <ErrorNotice error={withdraw.error} />
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data && (
        <Panel title={t(text ? "past.results" : "past.latest")}>
          {found.data.hits.length === 0 && <p role="status">{t(text ? "past.nothing" : "past.empty")}</p>}
          <ul className="divide-y divide-line">
            {found.data.hits.map((x) => {
              const to = address(x);
              return (
                <li key={`${x.kind}-${x.id}`} className="grid gap-1 py-3">
                  <p className="flex flex-wrap items-center gap-x-3">
                    {to ? (
                      <Link to={to} className="font-semibold">
                        {x.title}
                      </Link>
                    ) : (
                      <span className="font-semibold">{x.title}</span>
                    )}
                    <Tag>{t(`found.${x.kind}`)}</Tag>
                  </p>
                  {x.snippet && <p className="max-w-prose break-words">{x.snippet}</p>}
                  <p className="text-sm text-muted">{[x.project, day(x.at, "en")].filter(Boolean).join(", ")}</p>
                  {x.kind === "collection" && found.data.may_withdraw && (
                    <div>
                      <Button
                        aria-label={t("past.withdrawNamed", { name: x.title })}
                        onClick={() => {
                          if (confirm(t("past.withdrawSure", { name: x.title }))) {
                            withdraw.mutate(() => unwrap(client.POST("/api/shared-lessons/{shared_id}/withdraw", { params: { path: { shared_id: x.id } } })));
                          }
                        }}
                      >
                        {t("past.withdraw")}
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {found.data.more && <p>{t("past.more")}</p>}
        </Panel>
      )}
    </Page>
  );
}
