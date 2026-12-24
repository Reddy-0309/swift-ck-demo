/** What a worker sees without a connection. Nothing here asks the service anything. */
import { LogOut } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useMatch } from "react-router";
import { useSession } from "@/app/session";
import { Button, Loading, Notice, Page, Panel, Tag, TextField } from "@/design/ui";
import { Answer } from "@/features/knowledge/Answer";
import { In, Isolated } from "@/features/knowledge/parts";
import { Lesson as Words } from "@/features/learn/Lesson";
import { ApiError } from "@/lib/api";
import { ago } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { keepTime, lessonRead, lockOf, note, open, useCopy, type Copy, type Guide, type KeptAnswer, type KeptParts, type Lesson } from "./copy";

/** The service cannot be reached. Anything it did answer, such as "not allowed", is final. */
export const isAway = (error: unknown) => error instanceof ApiError && ["offline", "unavailable"].includes(error.code);

/** Time goes on while a screen is open, so a guide can lock before somebody's eyes. */
function useClock() {
  useEffect(() => {
    const id = setInterval(() => void keepTime(), 60_000);
    return () => clearInterval(id);
  }, []);
}

function Status({ copy }: { copy: Copy }) {
  const { t, language } = useI18n();
  return (
    <Notice>
      {t("offline.checked", { ago: ago(copy.seen - copy.deviceTime, language) })}
    </Notice>
  );
}

/** Why something cannot be read now, and whom to ask instead. */
function Locked({ why, contact, language }: { why: "clock" | "age"; contact?: string | null | undefined; language: string }) {
  const { t } = useI18n();
  return (
    <Notice kind="error">
      <p className="font-semibold">{t(why === "clock" ? "offline.clock" : "offline.locked")}</p>
      <p className="mt-2">{t("offline.ask")}</p>
      <p className="text-lg font-bold">{contact ? <In language={language}><Isolated text={contact} language={language} /></In> : t("offline.supervisor")}</p>
    </Notice>
  );
}

function Mark({ copy, item }: { copy: Copy; item: Guide | Lesson }) {
  const { t } = useI18n();
  if (!item.record) return <Tag>{t("offline.absent")}</Tag>;
  return lockOf(copy, item) ? <Tag kind="bad">{t("offline.lockedTag")}</Tag> : null;
}

function Row({ to, children, mark }: { to: string; children: ReactNode; mark: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-3 py-1">
      <Link to={to} className="flex min-h-11 items-center font-semibold">
        {children}
      </Link>
      {mark}
    </li>
  );
}

export function OfflineList() {
  const { t } = useI18n();
  const { copy } = useCopy();
  const [wanted, setWanted] = useState("");
  useClock();
  if (!copy) return <Notice>{t("offline.missing")}</Notice>;
  const guides = copy.guides.filter((g) => g.title.toLocaleLowerCase().includes(wanted.trim().toLocaleLowerCase()));
  return (
    <>
      <Status copy={copy} />
      {copy.turnedBack && <Locked why="clock" language={copy.language} />}
      <Panel title={t("field.all")}>
        <TextField type="search" label={t("offline.filter")} value={wanted} onChange={(e) => setWanted(e.target.value)} />
        {copy.restricted > 0 && <p>{t("keep.restricted", { count: copy.restricted })}</p>}
        {copy.otherLanguage > 0 && <p>{t("keep.other", { count: copy.otherLanguage })}</p>}
        <ul className="divide-y divide-line">
          {guides.map((g) => (
            <Row key={g.key} to={`/field/${encodeURIComponent(g.key)}`} mark={<Mark copy={copy} item={g} />}>
              <In language={copy.language}>{g.title}</In>
            </Row>
          ))}
        </ul>
      </Panel>
      {copy.lessons.length > 0 && (
        <Panel title={t("offline.lessons")}>
          <ul className="divide-y divide-line">
            {copy.lessons.map((x) => (
              <Row
                key={x.step_id}
                to={`/learn/${x.course_id}/${x.step_id}`}
                mark={
                  <>
                    {x.done && <Tag kind="good">{t("step.done")}</Tag>}
                    <Mark copy={copy} item={x} />
                  </>
                }
              >
                <In language={x.language}>{`${x.course}: ${x.title}`}</In>
              </Row>
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}

/** Undefined while it is read, null when there is nothing to show. */
function useWords(item: Guide | Lesson | undefined, locked: boolean): unknown {
  const [words, setWords] = useState<{ record: string; value: unknown }>();
  const record = locked ? undefined : item?.record;
  useEffect(() => {
    let wanted = true;
    if (!item || !record) return;
    open(item).then(
      (value) => wanted && setWords({ record, value: value ?? null }),
      () => wanted && setWords({ record, value: null }),
    );
    return () => {
      wanted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- a new record is a new text
  }, [record]);
  if (!record) return null;
  return words?.record === record ? words.value : undefined;
}

export function OfflineGuide({ guideKey }: { guideKey: string }) {
  const { t } = useI18n();
  const { copy } = useCopy();
  useClock();
  const guide = copy?.guides.find((g) => g.key === guideKey);
  const why = copy && guide ? lockOf(copy, guide) : null;
  const reply = useWords(guide, why !== null) as KeptAnswer | null | undefined;
  const shown = reply ? guide?.version_id : undefined;
  const language = copy?.language ?? "en";
  useEffect(() => {
    if (shown) void note({ kind: "guide", version_id: shown, language });
  }, [shown, language]);
  return (
    <>
      {copy && <Status copy={copy} />}
      {guide && why && (
        <>
          <h2>
            <In language={language}>{guide.title}</In>
          </h2>
          <Locked why={why} contact={guide.contact} language={language} />
        </>
      )}
      {!why && reply === undefined && <Loading />}
      {!why && reply === null && <Notice kind="error">{t("offline.missing")}</Notice>}
      {!why && reply && <Answer reply={reply} language={language} onLanguage={() => undefined} />}
    </>
  );
}

export function OfflineLesson({ stepId }: { stepId: string }) {
  const { t } = useI18n();
  const { copy } = useCopy();
  useClock();
  const lesson = copy?.lessons.find((x) => x.step_id === stepId);
  const why = copy && lesson ? lockOf(copy, lesson) : null;
  const parts = useWords(lesson, why !== null) as KeptParts | null | undefined;
  const [saved, setSaved] = useState(false);
  return (
    <>
      {copy && <Status copy={copy} />}
      {lesson && (
        <h2>
          <In language={lesson.language}>{lesson.title}</In>
        </h2>
      )}
      {lesson && why && <Locked why={why} language={lesson.language} />}
      {!why && parts === undefined && <Loading />}
      {!why && parts === null && <Notice kind="error">{t("offline.missing")}</Notice>}
      {!why && parts && lesson && (
        <Panel>
          <Words parts={parts} language={lesson.language} />
          {!lesson.done && (
            <div>
              <Button kind="primary" onClick={() => void lessonRead(lesson).then(() => setSaved(true))}>
                {t("learn.read")}
              </Button>
            </div>
          )}
          <div aria-live="polite">{saved && <Notice kind="done">{t("offline.done")}</Notice>}</div>
        </Panel>
      )}
    </>
  );
}

/** The whole app when it was opened without a connection. The addresses are those of the full app. */
export function OfflineApp() {
  const { t } = useI18n();
  const { copy } = useCopy();
  const { signOut, retry } = useSession();
  const guide = useMatch("/field/:key");
  const lesson = useMatch("/learn/:course/:step");
  return (
    <div className="min-h-dvh">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-2xl flex-wrap items-center justify-between gap-2 px-4 py-2">
          <p>
            <bdi className="text-lg font-bold">{copy?.org.name}</bdi>
            <bdi className="block text-sm">{copy?.name}</bdi>
          </p>
          <Button onClick={() => void signOut()}>
            <LogOut aria-hidden className="size-5 rtl:-scale-x-100" />
            {t("signin.out")}
          </Button>
        </div>
      </header>
      <main id="main" className="mx-auto grid max-w-2xl gap-4 px-4 py-6">
        <Page title={t(guide ? "field.guide" : "field.title")} actions={guide || lesson ? <Link to="/field" className="btn">{t("field.back")}</Link> : undefined}>
          {guide ? <OfflineGuide guideKey={guide.params.key ?? ""} /> : lesson ? <OfflineLesson stepId={lesson.params.step ?? ""} /> : <OfflineList />}
          <div>
            <Button onClick={retry}>{t("offline.retry")}</Button>
          </div>
        </Page>
      </main>
    </div>
  );
}
