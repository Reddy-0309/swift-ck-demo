import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useCourseGuides, type Question } from "@/features/courses/data";
import { useView, Views } from "@/features/courses/parts";
import { newQuestion, QuestionEditor } from "@/features/courses/QuestionEditor";
import { useChange, useKeys } from "@/features/knowledge/data";
import { LanguageName, LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";

type Card = Schemas["CardOut"];
const SWITCHES = [
  ["rewards", "engage.rewards", "engage.rewardsHint"],
  ["leaderboard", "engage.leaderboard", "engage.leaderboardHint"],
  ["feed", "engage.feed", "engage.feedHint"],
  ["questions", "ask.title", "engage.askHint"],
] as const;
const STATES = ["waiting", "shown", "hidden"] as const;

function useSettings() {
  const key = useKeys();
  return useQuery({ queryKey: key("engagement"), queryFn: ({ signal }) => unwrap(client.GET("/api/engagement", { signal })) });
}

function Switches({ now }: { now: Schemas["ExtrasOut"] }) {
  const { t } = useI18n();
  const save = useChange<unknown>();
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const on = (name: string) => v[name] === "on";
    const body = { rewards: on("rewards"), leaderboard: on("leaderboard"), feed: on("feed"), questions: on("questions"), row_version: now.row_version };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/engagement", { body })));
  };
  return (
    <form className="grid gap-4" onSubmit={submit}>
      {SWITCHES.map(([name, label, hint]) => (
        <Check key={name} name={name} label={t(label)} hint={t(hint)} defaultChecked={now[name]} />
      ))}
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <div>
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("app.save")}
        </Button>
      </div>
    </form>
  );
}

function Settings() {
  const { t } = useI18n();
  const now = useSettings();
  return (
    <Panel title={t("engage.settings")}>
      <p className="max-w-prose">{t("engage.help")}</p>
      {now.error && <ErrorNotice error={now.error} onRetry={() => void now.refetch()} />}
      {now.isPending && <Loading />}
      {now.data && <Switches key={now.data.row_version} now={now.data} />}
    </Panel>
  );
}

function CardDialog({ card, onClose }: { card: Card | null; onClose: () => void }) {
  const { t } = useI18n();
  const { org } = useMe();
  const guides = useCourseGuides();
  const [language, setLanguage] = useState(card?.language ?? org.default_language);
  const [question, setQuestion] = useState<Question | null>(card?.question ?? null);
  const save = useChange<unknown>(onClose);
  const words = { lang: language, dir: direction(language) };
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { title: v["title"] ?? "", text: v["text"] ?? "", language, guide_id: v["guide_id"] || null, question, row_version: card?.row_version ?? 0 };
    if (save.isPending) return;
    save.mutate(() => unwrap(card ? client.PUT("/api/feed-cards/{card_id}", { params: { path: { card_id: card.id } }, body }) : client.POST("/api/feed-cards", { body })));
  };
  return (
    <Dialog title={t(card ? "card.change" : "card.new")} wide onClose={onClose}>
      <ErrorNotice error={guides.error} />
      {guides.isPending && <Loading />}
      {guides.data && (
        <form className="grid gap-4" onSubmit={submit}>
          <TextField name="title" required maxLength={200} label={t("courses.name")} defaultValue={card?.title} {...words} />
          <TextArea name="text" required maxLength={600} rows={4} label={t("card.text")} defaultValue={card?.text} {...words} />
          <div className="grid gap-4 sm:grid-cols-2">
            <LanguageSelect label={t("courses.language")} value={language} onChange={(e) => setLanguage(e.target.value)} />
            <SelectField name="guide_id" label={t("card.guide")} defaultValue={card?.guide_id ?? ""}>
              <option value="">{t("card.noGuide")}</option>
              {guides.data.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.title}
                </option>
              ))}
            </SelectField>
          </div>
          <Check label={t("card.withQuestion")} checked={question !== null} onChange={(e) => setQuestion(e.target.checked ? newQuestion() : null)} />
          {question && <QuestionEditor question={question} language={language} onChange={setQuestion} />}
          <ErrorNotice error={save.error} />
          <div>
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("app.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function Cards() {
  const { t } = useI18n();
  const key = useKeys();
  const settings = useSettings();
  const list = useQuery({ queryKey: key("feed-cards"), queryFn: ({ signal }) => unwrap(client.GET("/api/feed-cards", { signal })) });
  const [open, setOpen] = useState<Card | "new" | null>(null);
  const move = useChange<unknown>();
  const to = (card: Card, state: "published" | "archived") =>
    move.mutate(() => unwrap(client.POST("/api/feed-cards/{card_id}/state", { params: { path: { card_id: card.id } }, body: { state, row_version: card.row_version } })));
  return (
    <Panel title={t("engage.cards")}>
      {settings.data && !settings.data.feed && <Notice>{t("card.off")}</Notice>}
      <div>
        <Button kind="primary" onClick={() => setOpen("new")}>
          {t("card.new")}
        </Button>
      </div>
      {open && <CardDialog card={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <ErrorNotice error={move.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("card.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((c) => (
          <li key={c.id} className="grid gap-2 py-3">
            <div className="flex flex-wrap items-center gap-3">
              <h3 lang={c.language} dir={direction(c.language)}>
                {c.title}
              </h3>
              <Tag kind={c.state === "published" ? "good" : "plain"}>{named(t, "card", c.state)}</Tag>
              <span className="text-muted">
                <LanguageName code={c.language} />
              </span>
            </div>
            <p lang={c.language} dir={direction(c.language)} className="max-w-prose whitespace-pre-line">
              {c.text}
            </p>
            {c.state !== "draft" && <p className="text-sm text-muted">{t("card.seen", { seen: c.seen, right: c.right })}</p>}
            <div className="flex flex-wrap gap-2">
              {c.state === "draft" && (
                <>
                  <Button aria-label={t("enrol.changeOf", { name: c.title })} onClick={() => setOpen(c)}>
                    {t("enrol.change")}
                  </Button>
                  <Button
                    busy={move.isPending}
                    onClick={() => {
                      if (confirm(t("card.publishSure", { name: c.title }))) to(c, "published");
                    }}
                  >
                    {t("card.publish")}
                  </Button>
                </>
              )}
              {c.state !== "archived" && (
                <Button busy={move.isPending} onClick={() => to(c, "archived")}>
                  {t("card.archive")}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function Asked({ question }: { question: Schemas["ToAnswer"] }) {
  const { t, language } = useI18n();
  const [answer, setAnswer] = useState(question.answer);
  const send = useChange<unknown>();
  const go = (state: "shown" | "hidden") =>
    send.mutate(() => unwrap(client.POST("/api/course-questions/{question_id}", { params: { path: { question_id: question.id } }, body: { state, answer } })));
  return (
    <li className="grid gap-3 py-4 first:pt-0">
      <div>
        <p className="font-semibold whitespace-pre-line" dir="auto">
          {question.text}
        </p>
        <p className="text-sm text-muted">{t("asked.by", { name: question.learner, course: question.course, at: dateTime(question.asked_at, language) })}</p>
      </div>
      <TextArea maxLength={4000} dir="auto" label={t("asked.answer")} hint={t("asked.help")} value={answer} onChange={(e) => setAnswer(e.target.value)} />
      <ErrorNotice error={send.error} />
      <div className="flex flex-wrap gap-2">
        <Button kind="primary" disabled={!answer.trim()} busy={send.isPending} onClick={() => go("shown")}>
          {t("asked.show")}
        </Button>
        {question.state !== "hidden" && (
          <Button busy={send.isPending} onClick={() => go("hidden")}>
            {t("asked.hide")}
          </Button>
        )}
      </div>
    </li>
  );
}

function Questions() {
  const { t } = useI18n();
  const key = useKeys();
  const [state, setState] = useState<(typeof STATES)[number]>("waiting");
  const list = useQuery({
    queryKey: key("course-questions", state),
    queryFn: ({ signal }) => unwrap(client.GET("/api/course-questions", { params: { query: { state } }, signal })),
  });
  return (
    <Panel title={t("engage.questions")}>
      <div className="max-w-xs">
        <SelectField label={t("awards.state")} value={state} onChange={(e) => setState(STATES.find((s) => s === e.target.value) ?? "waiting")}>
          {STATES.map((s) => (
            <option key={s} value={s}>
              {t(`asked.${s}`)}
            </option>
          ))}
        </SelectField>
      </div>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("asked.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((q) => (
          <Asked key={q.id} question={q} />
        ))}
      </ul>
    </Panel>
  );
}

const ALL: readonly (readonly [string, Key])[] = [
  ["questions", "engage.questions"],
  ["cards", "engage.cards"],
  ["settings", "engage.settings"],
];

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const wanted = useView(["questions", "cards", "settings"]);
  const manage = can("course.manage");
  const view = manage ? wanted : "questions";
  return (
    <Page title={t("nav.engagement")}>
      {manage && <Views label={t("nav.engagement")} views={ALL} now={view} />}
      {view === "settings" && <Settings />}
      {view === "cards" && <Cards />}
      {view === "questions" && <Questions />}
    </Page>
  );
}
