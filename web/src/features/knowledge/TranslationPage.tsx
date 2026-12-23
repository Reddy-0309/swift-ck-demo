import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type SyntheticEvent } from "react";
import { Link, useBlocker, useParams } from "react-router";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Tag, TextArea, TextField } from "@/design/ui";
import { ApiError, client, unwrap, type Schemas } from "@/lib/api";
import { languageName, named, type Translation } from "@/lib/content";
import { same } from "@/lib/draft";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { useKeys, useStep } from "./data";
import { GuideText, In, LanguageName, RiskTag, StateTag } from "./parts";
import { Comments, Decisions } from "./VersionPage";

type Problem = Schemas["ProblemOut"];

interface Words {
  title: string;
  escalation: string;
  blocks: Record<string, string>;
}

const wordsOf = (x: Translation): Words => ({
  title: x.title,
  escalation: x.escalation_route ?? "",
  blocks: Object.fromEntries(x.blocks.map((b) => [b.key, b.text])),
});

function useProblemText() {
  const { t } = useI18n();
  return (p: Problem | undefined): string | undefined =>
    p &&
    [
      named(t, "problem", p.code),
      p.missing.length > 0 && t("problem.missing", { values: p.missing.join(", ") }),
      p.added.length > 0 && t("problem.added", { values: p.added.join(", ") }),
    ]
      .filter(Boolean)
      .join(" ");
}

function Theirs({ text, mine, language }: { text: string | undefined; mine: string; language: string }) {
  const { t } = useI18n();
  if (text === undefined || text === mine) return null;
  return (
    <p className="border-s-4 border-control ps-2 text-sm">
      {t("tr.theirs", { text: "" })}
      <In language={language}>{text}</In>
    </p>
  );
}

/** Source and translation block by block. The preview uses the same parts that readers get. */
function Form({ tr, onDirty }: { tr: Translation; onDirty: (dirty: boolean) => void }) {
  const { t } = useI18n();
  const problemText = useProblemText();
  const editable = tr.actions.includes("edit");
  const [start, setStart] = useState(tr);
  const [words, setWords] = useState(() => wordsOf(tr));
  const [theirs, setTheirs] = useState<Translation | null>(null);
  const [saved, setSaved] = useState(false);
  const step = useStep<Translation>("translation", tr.id, (now) => {
    setStart(now);
    setWords(wordsOf(now));
    setTheirs(null);
    setSaved(true);
  });
  const dirty = !same(words, wordsOf(start));
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (confirm(t("version.leave"))) blocker.proceed();
    else blocker.reset();
  }, [blocker, t]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [dirty]);

  const language = languageName(tr.language);
  const dir = direction(tr.language);
  const params = { path: { translation_id: tr.id } };
  const save = (e: SyntheticEvent) => {
    e.preventDefault();
    if (step.isPending) return;
    const body = {
      row_version: (theirs ?? start).row_version,
      title: words.title,
      escalation_route: words.escalation.trim() || null,
      blocks: words.blocks,
    };
    step.mutate(() => unwrap(client.PUT("/api/translations/{translation_id}", { params, body })), {
      onError: (error) => {
        if (error instanceof ApiError && error.code === "stale") {
          void unwrap(client.GET("/api/translations/{translation_id}", { params })).then(setTheirs);
        }
      },
    });
  };
  const change = (part: Partial<Words>) => {
    setSaved(false);
    setWords((w) => ({ ...w, ...part }));
  };
  const other = theirs && wordsOf(theirs);
  const pair = "grid gap-3 border-b border-line pb-4 lg:grid-cols-2 lg:gap-5";
  return (
    <form className="grid gap-4" onSubmit={save}>
      <Panel>
        <div className={pair}>
          <p>
            <span className="block text-sm text-muted">{t("tr.source")}</span>
            <In language={tr.version.language}>{tr.version.title}</In>
          </p>
          <div>
            <TextField label={t("tr.titleIn", { language })} lang={tr.language} dir={dir} readOnly={!editable} maxLength={300} value={words.title} onChange={(e) => change({ title: e.target.value })} />
            <Theirs language={tr.language} text={other?.title} mine={words.title} />
          </div>
        </div>
        {tr.blocks.map((b, i) => (
          <div key={b.key} className={pair}>
            <div>
              <p className="text-sm text-muted">
                {t("version.number", { number: i + 1 })}, {named(t, "block", b.type).toLowerCase()}
              </p>
              <p lang={tr.version.language} dir={direction(tr.version.language)}>
                {b.source}
              </p>
            </div>
            <div>
              <TextArea
                label={t("tr.text", { number: i + 1, language })}
                lang={tr.language}
                dir={dir}
                readOnly={!editable}
                maxLength={6000}
                value={words.blocks[b.key] ?? ""}
                error={problemText(start.problems.find((p) => p.block_key === b.key))}
                onChange={(e) => change({ blocks: { ...words.blocks, [b.key]: e.target.value } })}
              />
              <Theirs language={tr.language} text={other?.blocks[b.key]} mine={words.blocks[b.key] ?? ""} />
            </div>
          </div>
        ))}
        {tr.source_escalation_route && (
          <div className="grid gap-3 lg:grid-cols-2 lg:gap-5">
            <p>
              <span className="block text-sm text-muted">{t("version.escalation")}</span>
              <In language={tr.version.language}>{tr.source_escalation_route}</In>
            </p>
            <div>
              <TextField label={t("tr.escalationIn", { language })} lang={tr.language} dir={dir} readOnly={!editable} maxLength={300} value={words.escalation} onChange={(e) => change({ escalation: e.target.value })} />
              <Theirs language={tr.language} text={other?.escalation} mine={words.escalation} />
            </div>
          </div>
        )}
        {editable && (
          <>
            {start.problems
              .filter((p) => !p.block_key)
              .map((p, i) => (
                <p key={i}>{problemText(p)}</p>
              ))}
            {theirs ? <Notice kind="error">{t("tr.stale")}</Notice> : <ErrorNotice error={step.error} />}
            {dirty && <Notice>{t("version.unsaved")}</Notice>}
            {saved && !dirty && <Notice kind="done">{t("app.saved")}</Notice>}
            <div>
              <Button type="submit" kind="primary" busy={step.isPending}>
                {t("app.save")}
              </Button>
            </div>
          </>
        )}
      </Panel>
      <Panel title={t("tr.preview")}>
        {words.title.trim() && (
          <h3 lang={tr.language} dir={dir} className="text-lg font-bold">
            {words.title}
          </h3>
        )}
        <GuideText language={tr.language} lines={tr.blocks.map((b) => ({ id: b.key, type: b.type, text: words.blocks[b.key] ?? "" }))} />
      </Panel>
    </form>
  );
}

function Steps({ tr, dirty }: { tr: Translation; dirty: boolean }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const [stopping, setStopping] = useState(false);
  const step = useStep<Translation>("translation", tr.id);
  const may = (a: string) => tr.actions.includes(a);
  const params = { path: { translation_id: tr.id } };
  const decide = (approve: boolean) =>
    step.mutate(() =>
      unwrap(client.POST("/api/translations/{translation_id}/decision", { params, body: { content_hash: tr.content_hash ?? "", approve, note } })),
    );
  const waits = tr.state === "draft" && may("edit") && !may("submit");
  if (!waits && !["submit", "recall", "decide", "withdraw"].some(may)) return null;
  return (
    <Panel title={may("decide") ? t("review.decide") : named(t, "state", tr.state)}>
      <ErrorNotice error={step.error} />
      {waits && <p>{t("tr.waits")}</p>}
      {may("decide") && (
        <TextArea label={t("review.note")} hint={t("review.noteHint")} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      )}
      <div className="flex flex-wrap gap-2">
        {may("submit") && (
          <Button
            kind="primary"
            busy={step.isPending}
            disabled={dirty || tr.problems.length > 0}
            onClick={() =>
              step.mutate(() => unwrap(client.POST("/api/translations/{translation_id}/submit", { params, body: { row_version: tr.row_version } })))
            }
          >
            {t("version.submit")}
          </Button>
        )}
        {may("decide") && (
          <>
            <Button kind="primary" busy={step.isPending} onClick={() => decide(true)}>
              {t("review.approve")}
            </Button>
            <Button kind="danger" busy={step.isPending} onClick={() => decide(false)}>
              {t("review.return")}
            </Button>
          </>
        )}
        {may("recall") && (
          <Button busy={step.isPending} onClick={() => step.mutate(() => unwrap(client.POST("/api/translations/{translation_id}/recall", { params })))}>
            {t("version.recall")}
          </Button>
        )}
        {may("withdraw") && (
          <Button kind="danger" onClick={() => setStopping(true)}>
            {t("review.withdraw")}
          </Button>
        )}
      </div>
      {stopping && (
        <Dialog title={t("review.withdraw")} onClose={() => setStopping(false)}>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              const reason = formValues(e.currentTarget)["reason"] ?? "";
              step.mutate(() => unwrap(client.POST("/api/translations/{translation_id}/withdraw", { params, body: { reason } })), {
                onSuccess: () => setStopping(false),
              });
            }}
          >
            <p>{t("tr.withdrawHelp")}</p>
            <ErrorNotice error={step.error} />
            <TextArea name="reason" label={t("studio.reason")} maxLength={500} required />
            <div>
              <Button type="submit" kind="danger" busy={step.isPending}>
                {t("review.withdraw")}
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </Panel>
  );
}

export function Component() {
  const { translationId = "" } = useParams();
  const { t } = useI18n();
  const key = useKeys();
  const [dirty, setDirty] = useState(false);
  const query = useQuery({
    queryKey: key("translation", translationId),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/translations/{translation_id}", { params: { path: { translation_id: translationId } }, signal })),
  });
  const tr = query.data;
  if (!tr) {
    return <Page title={t("tr.list")}>{query.error ? <ErrorNotice error={query.error} onRetry={() => void query.refetch()} /> : <Loading />}</Page>;
  }
  const language = languageName(tr.language);
  const open = tr.state !== "approved" && tr.state !== "withdrawn";
  return (
    <Page
      key={tr.id}
      title={t("tr.title", { language, title: tr.version.title })}
      actions={
        <Link className="btn" to={`/versions/${tr.version.id}`}>
          {t("tr.guide")}
        </Link>
      }
    >
      <Panel>
        <div className="flex flex-wrap items-center gap-2">
          <StateTag state={tr.state} />
          <RiskTag risk={tr.version.risk} />
          {open && <Tag kind="strong">{t("tr.needsReview")}</Tag>}
          <span className="text-muted">
            <LanguageName code={tr.language} />, {t("tr.revision", { number: tr.revision }).toLowerCase()}, {t("guides.version", { number: tr.version.number }).toLowerCase()}
          </span>
        </div>
        {open && tr.origin === "sample" && <Notice>{t("tr.sample", { language })}</Notice>}
        {open && tr.origin === "copied" && <Notice>{t("tr.copied")}</Notice>}
        {tr.stop_reason && <p>{t("version.stopped", { reason: tr.stop_reason })}</p>}
      </Panel>
      <Form key={`${tr.id}-${tr.state}`} tr={tr} onDirty={setDirty} />
      <Steps tr={tr} dirty={dirty} />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Decisions rows={tr.decisions} />
        <Comments versionId={tr.version.id} blocks={tr.blocks} comments={tr.comments} language={tr.language} />
      </div>
    </Page>
  );
}
