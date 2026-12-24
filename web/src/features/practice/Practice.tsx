import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";
import { Button, ErrorNotice, Loading, Notice, Page, Tag } from "@/design/ui";
import { In, Isolated } from "@/features/knowledge/parts";
import { useLearnKeys } from "@/features/learn/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { direction, useI18n } from "@/lib/i18n";
import type { Attempt } from "./data";
import { Player } from "./Player";

type Card = Schemas["PracticeCard"];
type Mode = Attempt["mode"];
const LABEL = { assisted: "practice.assisted", independent: "practice.independent" } as const;

function useStart() {
  const navigate = useNavigate();
  const queries = useQueryClient();
  const key = useLearnKeys();
  return useMutation({
    mutationFn: ({ id, mode }: { id: string; mode: Mode }) =>
      unwrap(client.POST("/api/practice/{scenario_id}/attempts", { params: { path: { scenario_id: id } }, body: { mode } })),
    onSuccess: async (now) => {
      const id = now.id ?? "";
      queries.setQueryData(key("attempt", id), now);
      await navigate(`/practice/${id}`);
    },
  });
}

function Way({ card, mode, start }: { card: Card; mode: Mode; start: ReturnType<typeof useStart> }) {
  const { t } = useI18n();
  const record = card[mode];
  return (
    <div className="grid content-start gap-1">
      <Button
        kind={mode === "assisted" ? "primary" : "plain"}
        busy={start.isPending}
        aria-label={`${t(LABEL[mode])}: ${card.title}`}
        onClick={() => start.mutate({ id: card.id, mode })}
      >
        {t(LABEL[mode])}
      </Button>
      {record.attempts > 0 && (
        <p className="text-sm">
          {record.passed && (
            <>
              <Tag kind="good">{t("practice.passed")}</Tag>{" "}
            </>
          )}
          {t("practice.best", { score: record.best ?? 0, count: record.attempts })}
        </p>
      )}
    </div>
  );
}

export function PracticeHome() {
  const { t } = useI18n();
  const key = useLearnKeys();
  const start = useStart();
  const list = useQuery({ queryKey: key("practice"), queryFn: ({ signal }) => unwrap(client.GET("/api/practice", { signal })) });
  return (
    <Page title={t("nav.practice")}>
      <p className="max-w-prose">{t("practice.help")}</p>
      <ErrorNotice error={start.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("practice.none")}</Notice>}
      {list.data && list.data.length > 0 && <ul className="grid gap-4">
        {list.data.map((c) => (
          <li key={c.id} className="grid gap-4 rounded-lg border border-line bg-surface p-4 sm:p-5">
            <div className="grid gap-1">
              <h2>
                <In language={c.language}>{c.title}</In>
              </h2>
              <p lang={c.language} dir={direction(c.language)} className="max-w-prose">
                <Isolated text={c.situation} language={c.language} />
              </p>
            </div>
            {c.paused ? (
              <Notice>{t("practice.paused")}</Notice>
            ) : (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Way card={c} mode="assisted" start={start} />
                  <Way card={c} mode="independent" start={start} />
                </div>
                <p className="text-sm text-muted">{t(c.unseen ? "practice.unseen" : "practice.same")}</p>
              </>
            )}
          </li>
        ))}
      </ul>}
    </Page>
  );
}

export function AttemptPage() {
  const { attemptId = "" } = useParams();
  const { t } = useI18n();
  const key = useLearnKeys();
  const queries = useQueryClient();
  const start = useStart();
  const path = { attempt_id: attemptId };
  const attempt = useQuery({
    queryKey: key("attempt", attemptId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/practice/attempts/{attempt_id}", { params: { path }, signal })),
  });
  const act = useMutation({
    mutationFn: (step: () => Promise<Attempt>) => step(),
    onSuccess: async (now) => {
      queries.setQueryData(key("attempt", attemptId), now);
      if (now.result) await queries.invalidateQueries({ queryKey: key("practice") });
    },
  });
  const now = attempt.data;
  const back = (
    <Link to="/practice" className="btn">
      {t("practice.all")}
    </Link>
  );
  return (
    <Page title={now?.title ?? t("nav.practice")} language={now?.language} actions={back}>
      {attempt.error && <ErrorNotice error={attempt.error} onRetry={() => void attempt.refetch()} />}
      {attempt.isPending && <Loading />}
      <ErrorNotice error={act.error ?? start.error} />
      {now && (
        <>
          <p>
            <Tag kind="strong">{t(LABEL[now.mode])}</Tag>
          </p>
          <Player
            attempt={now}
            busy={act.isPending}
            onHint={() => act.mutate(() => unwrap(client.POST("/api/practice/attempts/{attempt_id}/hint", { params: { path } })))}
            onChoose={(choice) =>
              act.mutate(() => unwrap(client.POST("/api/practice/attempts/{attempt_id}/choice", { params: { path }, body: { choice, after: now.said.length } })))
            }
          >
            <div className="flex flex-wrap gap-3">
              <Button kind="primary" busy={start.isPending} onClick={() => start.mutate({ id: now.scenario_id, mode: now.mode })}>
                {t("practice.again")}
              </Button>
              {now.mode === "assisted" && (
                <Button busy={start.isPending} onClick={() => start.mutate({ id: now.scenario_id, mode: "independent" })}>
                  {t("practice.independent")}
                </Button>
              )}
            </div>
          </Player>
        </>
      )}
    </Page>
  );
}
