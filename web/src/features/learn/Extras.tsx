import { useMutation, useQuery } from "@tanstack/react-query";
import { Award, Check as Tick, X } from "lucide-react";
import { useState, type SyntheticEvent } from "react";
import { Link } from "react-router";
import { Button, Check, ErrorNotice, Notice, Panel, Table, Tag, TextArea } from "@/design/ui";
import { Isolated } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { useLearnChange, useLearnKeys, useProgress } from "./parts";
import { isAnswered, QuestionField, type Given } from "./Quiz";

/** What the organisation has turned on for this person. Mostly nothing. */
export function useExtras() {
  const key = useLearnKeys();
  return useQuery({ queryKey: key("extras"), queryFn: ({ signal }) => unwrap(client.GET("/api/learn/extras", { signal })) });
}

function Card({ card, onNext }: { card: Schemas["CardShown"]; onNext: () => void }) {
  const { t } = useI18n();
  const [given, setGiven] = useState<Given>();
  const send = useMutation({
    mutationFn: () => unwrap(client.POST("/api/learn/feed/{card_id}", { params: { path: { card_id: card.id } }, body: { answer: given ?? null } })),
    onSuccess: () => {
      if (!card.question) onNext();
    },
  });
  const result = send.data;
  const words = { lang: card.language, dir: direction(card.language) };
  return (
    <div className="grid gap-4">
      <div {...words} className="grid gap-2">
        <h3 className="text-lg">{card.title}</h3>
        <p className="max-w-prose whitespace-pre-line">
          <Isolated text={card.text} language={card.language} />
        </p>
      </div>
      {card.guide_key && (
        <p>
          <Link to={`/field/${encodeURIComponent(card.guide_key)}`} className="inline-flex min-h-11 items-center">
            {t("feed.guide")}
          </Link>
        </p>
      )}
      {card.question && !result && <QuestionField asked={card.question} language={card.language} given={given} onChange={setGiven} />}
      <div aria-live="polite">
        {card.question && result && (
          <div className="grid gap-1">
            <p className={`flex items-center gap-1.5 font-semibold ${result.right ? "text-safe" : "text-danger"}`}>
              {result.right ? <Tick aria-hidden className="size-5" /> : <X aria-hidden className="size-5" />}
              {t(result.right ? "quiz.right" : "quiz.wrong")}
            </p>
            {!result.right && result.answer && (
              <p {...words} className="font-semibold whitespace-pre-line">
                {result.answer}
              </p>
            )}
            {result.explanation && <p {...words}>{result.explanation}</p>}
          </div>
        )}
      </div>
      <ErrorNotice error={send.error} />
      <div>
        {result && card.question ? (
          <Button kind="primary" onClick={onNext}>
            {t("feed.next")}
          </Button>
        ) : (
          <Button kind="primary" busy={send.isPending} disabled={card.question !== null && !isAnswered(given)} onClick={() => send.mutate()}>
            {t(card.question ? "video.check" : "learn.read")}
          </Button>
        )}
      </div>
    </div>
  );
}

function Feed() {
  const { t, language } = useI18n();
  const key = useLearnKeys();
  const progress = useProgress();
  const list = useQuery({
    queryKey: key("feed", language),
    // A card stays while the person reads the answer, also when they look at another window.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => unwrap(client.GET("/api/learn/feed", { params: { query: { language } }, signal })),
  });
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  const card = list.data?.[0];
  if (!card) return null;
  return (
    <Panel title={t("feed.title")}>
      <Card key={card.id} card={card} onNext={() => void progress()} />
    </Panel>
  );
}

function Rewards({ extras }: { extras: Schemas["MyExtras"] }) {
  const { t } = useI18n();
  const join = useLearnChange<unknown>();
  return (
    <Panel title={t("extras.title")}>
      <div className="flex flex-wrap gap-x-8 gap-y-1 text-lg font-semibold">
        <p>{t("extras.points", { n: extras.points })}</p>
        <p>{t("extras.days", { n: extras.days_in_a_row })}</p>
      </div>
      {extras.badges.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {extras.badges.map((b) => (
            <li key={b} className="flex items-center gap-2 rounded-md border border-line px-3 py-1.5">
              <Award aria-hidden className="size-5 shrink-0" />
              {t(`badge.${b}`)}
            </li>
          ))}
        </ul>
      )}
      {extras.leaderboard && (
        <div className="grid gap-3 border-t border-line pt-4">
          <h3>{t("board.title")}</h3>
          <ErrorNotice error={join.error} />
          <Check
            label={t("board.join")}
            hint={t("board.hint")}
            checked={extras.on_leaderboard}
            disabled={join.isPending}
            onChange={(e) => {
              const on = e.target.checked;
              join.mutate(() => unwrap(client.PUT("/api/learn/leaderboard", { body: { on } })));
            }}
          />
          {extras.teams.map((team) => (
            <div key={team.name}>
              <h4 className="font-semibold">{team.name}</h4>
              {team.enough ? (
                <Table
                  caption={team.name}
                  rows={team.ranks.map((r, i) => ({ ...r, id: i }))}
                  rowKey={(r) => r.id}
                  columns={[
                    { label: t("board.place"), cell: (r) => <bdi>{r.place}</bdi> },
                    {
                      label: t("board.name"),
                      cell: (r) => (
                        <>
                          <bdi>{r.name}</bdi> {r.me && <Tag kind="strong">{t("board.you")}</Tag>}
                        </>
                      ),
                    },
                    { label: t("board.points"), cell: (r) => <bdi>{r.points}</bdi> },
                  ]}
                />
              ) : (
                <p>{t("board.small")}</p>
              )}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

export function Extras() {
  const extras = useExtras();
  if (extras.error) return <ErrorNotice error={extras.error} onRetry={() => void extras.refetch()} />;
  if (!extras.data) return null;
  return (
    <>
      {extras.data.feed && <Feed />}
      {extras.data.rewards && <Rewards extras={extras.data} />}
    </>
  );
}

/** On a course: what others asked, and a place to ask. */
export function CourseQuestions({ courseId }: { courseId: string }) {
  const { t } = useI18n();
  const extras = useExtras();
  const key = useLearnKeys();
  const params = { path: { course_id: courseId } };
  const list = useQuery({
    enabled: extras.data?.questions === true,
    queryKey: key("questions", courseId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/learn/courses/{course_id}/questions", { params, signal })),
  });
  const ask = useLearnChange<unknown>();
  if (!extras.data?.questions) return null;
  return (
    <Panel title={t("ask.title")}>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.data?.length === 0 && <p>{t("ask.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((q) => (
          <li key={q.id} className="grid gap-1 py-3 first:pt-0">
            <p className="font-semibold whitespace-pre-line" dir="auto">
              {q.text}
            </p>
            {q.state !== "shown" && (
              <p>
                <Tag kind="strong">{t(q.state === "waiting" ? "ask.waiting" : "ask.hidden")}</Tag>
              </p>
            )}
            {q.answer && (
              <div>
                <p className="text-sm text-muted">{t("ask.answer")}</p>
                <p className="max-w-prose whitespace-pre-line" dir="auto">
                  {q.answer}
                </p>
              </div>
            )}
          </li>
        ))}
      </ul>
      <form
        className="grid gap-3"
        onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
          e.preventDefault();
          const form = e.currentTarget;
          const text = formValues(form)["text"] ?? "";
          if (!ask.isPending) {
            ask.mutate(async () => {
              await unwrap(client.POST("/api/learn/courses/{course_id}/questions", { params, body: { text } }));
              form.reset();
            });
          }
        }}
      >
        <TextArea name="text" required minLength={5} maxLength={1000} dir="auto" label={t("ask.write")} hint={t("ask.hint")} />
        <ErrorNotice error={ask.error} />
        {ask.isSuccess && <Notice kind="done">{t("ask.waiting")}</Notice>}
        <div>
          <Button type="submit" busy={ask.isPending}>
            {t("ask.send")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}
