import { useMutation, useQuery } from "@tanstack/react-query";
import { Sun } from "lucide-react";
import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { Link, Outlet, useOutletContext, useParams, useSearchParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Tag, TextField } from "@/design/ui";
import { Answer, type Reply } from "@/features/knowledge/Answer";
import { useAnswer, useKeys } from "@/features/knowledge/data";
import { In, LanguageSelect } from "@/features/knowledge/parts";
import { CoursesAbout } from "@/features/learn/parts";
import { useCopy } from "./copy";
import { KeepOnPhone } from "./Keep";
import { OfflineGuide, OfflineList, isAway } from "./Offline";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Item = Schemas["LibraryItem"];
const VIEWS = ["all", "task", "situation", "equipment"] as const;
type View = (typeof VIEWS)[number];

interface FieldContext {
  language: string;
  setLanguage: (code: string) => void;
}
const useField = () => useOutletContext<FieldContext>();

/** Kept in memory, so it lasts until the page is closed. */
let outdoorBefore = false;

/** Larger text and the strongest contrast, for reading in sunlight. */
function useOutdoor() {
  const [on, setOn] = useState(outdoorBefore);
  useEffect(() => {
    outdoorBefore = on;
    document.documentElement.toggleAttribute("data-outdoor", on);
    return () => document.documentElement.removeAttribute("data-outdoor");
  }, [on]);
  return [on, setOn] as const;
}

/** Shared by the list and one guide, so the chosen language stays while a person moves around. */
export function FieldLayout() {
  const { t, language: mine } = useI18n();
  const [language, setLanguage] = useState<string>(mine);
  const [outdoor, setOutdoor] = useOutdoor();
  const { me } = useMe();
  return (
    <div className="mx-auto grid w-full max-w-2xl gap-4">
      <Outlet context={{ language, setLanguage } satisfies FieldContext} />
      <Panel>
        <LanguageSelect label={t("field.language")} value={language} onChange={(e) => setLanguage(e.target.value)} />
        <div>
          <Button aria-pressed={outdoor} kind={outdoor ? "primary" : "plain"} onClick={() => setOutdoor(!outdoor)}>
            <Sun aria-hidden className="size-5" />
            {t("field.outdoor")}
          </Button>
        </div>
      </Panel>
      {!me.is_swift && <KeepOnPhone language={language} />}
    </div>
  );
}

const codes = (item: Item, view: View): string[] =>
  view === "task" ? item.task_ids : view === "situation" ? item.situation_codes : [...item.equipment_models, ...item.asset_ids];

function grouped(items: Item[], view: View): [string, Item[]][] {
  if (view === "all") return [["", items]];
  const groups = new Map<string, Item[]>();
  for (const item of items) for (const code of codes(item, view)) groups.set(code, [...(groups.get(code) ?? []), item]);
  return [...groups].sort(([a], [b]) => a.localeCompare(b));
}

function GuideLink({ item, language }: { item: Item; language: string }) {
  const { t } = useI18n();
  return (
    <div className="flex flex-wrap items-center gap-x-3 py-1">
      <Link to={`/field/${encodeURIComponent(item.key)}`} className="flex min-h-11 items-center font-semibold">
        <In language={item.title_language}>{item.title}</In>
      </Link>
      {!item.languages.includes(language) && <Tag>{t("field.otherLanguage")}</Tag>}
    </div>
  );
}

function Guides() {
  const { t } = useI18n();
  const { language } = useField();
  const key = useKeys();
  const [search, setSearch] = useSearchParams();
  const view = VIEWS.find((v) => v === search.get("by")) ?? "all";
  const { copy } = useCopy();
  const list = useQuery({
    queryKey: key("library", language),
    queryFn: ({ signal }) => unwrap(client.GET("/api/knowledge/guides", { params: { query: { language } }, signal })),
  });
  if (isAway(list.error) && copy) return <OfflineList />;
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (list.isPending) return <Loading />;
  if (list.data.length === 0) return <Notice>{t("field.none")}</Notice>;
  const groups = grouped(list.data, view);
  return (
    <Panel>
      <div role="group" aria-label={t("field.by")} className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {VIEWS.map((v) => (
          <Button key={v} aria-pressed={v === view} kind={v === view ? "primary" : "plain"} onClick={() => setSearch(v === "all" ? {} : { by: v }, { replace: true })}>
            {t(`field.${v}`)}
          </Button>
        ))}
      </div>
      {groups.length === 0 && <p>{t("field.noneHere")}</p>}
      {groups.map(([code, items]) => (
        <section key={code} aria-label={code || t("field.all")}>
          {code && (
            <h2 className="text-base text-muted">
              <bdi>{code}</bdi>
            </h2>
          )}
          <ul className="divide-y divide-line">
            {items.map((item) => (
              <li key={item.key}>
                <GuideLink item={item} language={language} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Panel>
  );
}

export function FieldHome() {
  const { t } = useI18n();
  const { language, setLanguage } = useField();
  const { org } = useMe();
  const result = useRef<HTMLDivElement>(null);
  // The question stays in memory: an address ends up in histories and logs.
  const ask = useMutation({
    mutationFn: ({ query, language: wanted }: { query: string; language: string }) =>
      unwrap(
        client.POST("/api/knowledge/resolve", {
          body: {
            contract_version: "1.0",
            tenant_id: org.id,
            request_id: crypto.randomUUID(),
            language: wanted,
            host_app_id: "swift-field",
            host_version: "1",
            query,
          },
        }),
      ),
  });
  const reply: Reply | undefined = ask.data;
  useEffect(() => {
    if (reply) result.current?.focus();
  }, [reply]);
  const asked = ask.variables;
  // A new language asks the same question again, so words in the old one never stay on screen.
  const { mutate } = ask;
  useEffect(() => {
    if (asked && asked.language !== language) mutate({ query: asked.query, language });
  }, [asked, language, mutate]);

  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const query = formValues(e.currentTarget)["query"]?.trim();
    if (query && !ask.isPending) ask.mutate({ query, language });
  };
  return (
    <Page title={t("field.title")}>
      <form role="search" onSubmit={submit} className="grid gap-3">
        <TextField name="query" type="search" label={t("field.search")} maxLength={500} autoComplete="off" enterKeyHint="search" />
        <Button type="submit" kind="primary" busy={ask.isPending}>
          {t("field.find")}
        </Button>
      </form>
      <ErrorNotice error={ask.error} />
      {ask.isPending && <Loading />}
      {reply && asked && (
        <div ref={result} tabIndex={-1} className="outline-none">
          <Answer reply={reply} language={asked.language} onLanguage={setLanguage}>
            <p className="mt-2 text-sm">{t("field.saved")}</p>
          </Answer>
        </div>
      )}
      <Guides />
    </Page>
  );
}

export function FieldGuide() {
  const { key: guideKey = "" } = useParams();
  const { t } = useI18n();
  const { language, setLanguage } = useField();
  const answer = useAnswer(guideKey, language);
  const { copy } = useCopy();
  const away = isAway(answer.error) && copy !== null;
  return (
    <Page title={t("field.guide")} actions={<Link to="/field" className="btn">{t("field.back")}</Link>}>
      {away && <OfflineGuide guideKey={guideKey} />}
      {answer.error && !away && <ErrorNotice error={answer.error} onRetry={() => void answer.refetch()} />}
      {answer.isPending && <Loading />}
      {answer.data && <Answer reply={answer.data} language={language} onLanguage={setLanguage} />}
      {answer.data?.outcome === "answer" && <CoursesAbout guideKey={guideKey} />}
    </Page>
  );
}
