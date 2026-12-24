import { useCallback, useState, type ReactNode, type SyntheticEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named, type Block, type Version } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { BlockFacts } from "./BlockFacts";
import { useChange, useGuide, useStep, useVersion } from "./data";
import { Editor } from "./Editor";
import { Impact } from "./Impact";
import { GuideText, In, LanguageName, LanguageSelect, RiskTag, StateTag } from "./parts";
import { Reach } from "./Reach";
import { SourcePane, type Span } from "./SourcePane";

type Step = ReturnType<typeof useStep<Version>>;
type Stop = "withdraw" | "suspend";

const spanOf = (b: Block): Span | null =>
  b.page != null && b.span_start != null && b.span_end != null ? { page: b.page, start: b.span_start, end: b.span_end } : null;

/** The text and its source side by side, for reading and deciding. */
function Reader({ version }: { version: Version }) {
  const { t } = useI18n();
  const [active, setActive] = useState<string | null>(null);
  const block = version.blocks.find((b) => b.key === active);
  return (
    <div className="reviewer grid items-start gap-4 lg:grid-cols-2">
      {version.source_id && (
        <SourcePane sourceId={version.source_id} label={version.source_label ?? ""} language={version.language} span={block ? spanOf(block) : null} />
      )}
      <ol aria-label={t("version.blocks")} className="grid gap-3">
        {version.blocks.map((b, i) => (
          <li key={b.key} className={`grid gap-2 rounded-lg border bg-surface p-3 ${active === b.key ? "border-brand outline-1 outline-brand" : "border-line"}`}>
            <p className="text-sm text-muted">
              {t("version.number", { number: i + 1 })}, {named(t, "block", b.type).toLowerCase()}
            </p>
            <GuideText language={version.language} lines={[{ id: b.key, type: b.type === "step" ? "plain" : b.type, text: b.text }]} />
            <BlockFacts block={b} />
            {b.page == null ? (
              <p className="text-sm">{t("version.noPassage", { reason: b.uncited_reason ?? "" })}</p>
            ) : (
              <div>
                <Button aria-pressed={active === b.key} aria-label={`${t("version.number", { number: i + 1 })}: ${t("version.passage", { page: b.page })}`} onFocus={() => setActive(b.key)} onClick={() => setActive(b.key)}>
                  {t("version.passage", { page: b.page })}
                </Button>
              </div>
            )}
          </li>
        ))}
        {version.escalation_route && (
          <li className="rounded-lg border border-line bg-surface p-3">
            <span className="block text-sm text-muted">{t("version.escalation")}</span>
            <In language={version.language}>{version.escalation_route}</In>
          </li>
        )}
      </ol>
    </div>
  );
}

function RiskDialog({ version, step, onClose }: { version: Version; step: Step; onClose: () => void }) {
  const { t } = useI18n();
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const values = formValues(e.currentTarget);
    const risk = (["LOW", "MEDIUM", "HIGH"] as const).find((r) => r === values["risk"]);
    if (!risk) return;
    step.mutate(
      () =>
        unwrap(
          client.POST("/api/versions/{version_id}/risk", {
            params: { path: { version_id: version.id } },
            body: { row_version: version.row_version, risk, reason: values["reason"] ?? "" },
          }),
        ),
      { onSuccess: onClose },
    );
  };
  return (
    <Dialog title={t("version.riskChange")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>{t("version.riskHelp")}</p>
        <ErrorNotice error={step.error} />
        <SelectField name="risk" label={t("version.risk")} defaultValue={version.risk}>
          {["LOW", "MEDIUM", "HIGH"].map((r) => (
            <option key={r} value={r}>
              {named(t, "risk", r)}
            </option>
          ))}
        </SelectField>
        <TextArea name="reason" label={t("studio.reason")} maxLength={1000} />
        <div>
          <Button type="submit" kind="primary" busy={step.isPending}>
            {t("version.riskChange")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Publishing, pausing and withdrawing first show what they touch. */
function ConfirmDialog({ version, step, what, onClose }: { version: Version; step: Step; what: Stop | "publish"; onClose: () => void }) {
  const { t } = useI18n();
  const params = { path: { version_id: version.id } };
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const { reason = "", from = "" } = formValues(e.currentTarget);
    const run = () => {
      if (what === "withdraw") return unwrap(client.POST("/api/versions/{version_id}/withdraw", { params, body: { reason } }));
      if (what === "suspend") return unwrap(client.POST("/api/versions/{version_id}/suspend", { params, body: { reason } }));
      const body = { content_hash: version.content_hash ?? "", effective_from: from ? new Date(from).toISOString() : null };
      return unwrap(client.POST("/api/versions/{version_id}/publish", { params, body }));
    };
    step.mutate(run, { onSuccess: onClose });
  };
  return (
    <Dialog wide title={t(`review.${what}`)} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>{t(`review.${what}Help`)}</p>
        <Impact versionId={version.id} />
        <ErrorNotice error={step.error} />
        {what === "publish" ? (
          <TextField name="from" type="datetime-local" label={t("review.publishDate")} />
        ) : (
          <TextArea name="reason" label={t("studio.reason")} maxLength={500} required />
        )}
        <div>
          <Button type="submit" kind={what === "publish" ? "primary" : "danger"} busy={step.isPending}>
            {t(`review.${what}`)}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function SubmitPanel({ version, step, dirty }: { version: Version; step: Step; dirty: boolean }) {
  const { t } = useI18n();
  const [minor, setMinor] = useState(false);
  const first = version.not_minor.includes("first_version");
  return (
    <Panel title={t("version.submit")}>
      {version.problems.length > 0 && (
        <ul className="ms-5 list-disc">
          {[...new Set(version.problems.map((p) => p.code))].map((code) => (
            <li key={code}>{named(t, "problem", code)}</li>
          ))}
        </ul>
      )}
      {!first &&
        (version.not_minor.length > 0 ? (
          <p>{t("version.notMinor", { why: version.not_minor.map((w) => named(t, "why", w)).join(", ") })}</p>
        ) : (
          <Check label={t("version.minor")} hint={t("version.minorHint")} checked={minor} onChange={(e) => setMinor(e.target.checked)} />
        ))}
      {dirty && <p>{t("version.unsaved")}</p>}
      <div>
        <Button
          kind="primary"
          busy={step.isPending}
          disabled={dirty || version.problems.length > 0}
          onClick={() =>
            step.mutate(() =>
              unwrap(
                client.POST("/api/versions/{version_id}/submit", {
                  params: { path: { version_id: version.id } },
                  body: { row_version: version.row_version, minor: minor && version.not_minor.length === 0 },
                }),
              ),
            )
          }
        >
          {t("version.submit")}
        </Button>
      </div>
    </Panel>
  );
}

function DecisionPanel({ version, step, onPublish }: { version: Version; step: Step; onPublish: () => void }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const [agreed, setAgreed] = useState(false);
  const can = (a: string) => version.actions.includes(a);
  const decide = (approve: boolean) =>
    step.mutate(() =>
      unwrap(
        client.POST("/api/versions/{version_id}/decision", {
          params: { path: { version_id: version.id } },
          body: { content_hash: version.content_hash ?? "", approve, note, confirm_minor: agreed },
        }),
      ),
    );
  const judging = can("decide");
  return (
    <Panel title={judging || can("publish") ? t("review.decide") : t("state.in_review")}>
      <p>{version.next_role ? t("review.next", { role: named(t, "task", version.next_role) }) : t("review.ready")}</p>
      {can("recall") && <p>{t("review.yours")}</p>}
      {judging && version.minor && version.next_role === "sme" && (
        <Check label={t("review.confirmMinor")} checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
      )}
      {(judging || can("return")) && (
        <TextArea label={t("review.note")} hint={t("review.noteHint")} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      )}
      <div className="flex flex-wrap gap-2">
        {can("publish") && (
          <Button kind="primary" onClick={onPublish}>
            {t("review.publish")}
          </Button>
        )}
        {judging && (
          <Button kind="primary" busy={step.isPending} onClick={() => decide(true)}>
            {t("review.approve")}
          </Button>
        )}
        {(judging || can("return")) && (
          <Button kind="danger" busy={step.isPending} onClick={() => decide(false)}>
            {t("review.return")}
          </Button>
        )}
        {can("recall") && (
          <Button
            busy={step.isPending}
            onClick={() => step.mutate(() => unwrap(client.POST("/api/versions/{version_id}/recall", { params: { path: { version_id: version.id } } })))}
          >
            {t("version.recall")}
          </Button>
        )}
      </div>
    </Panel>
  );
}

function Translations({ version }: { version: Version }) {
  const { t } = useI18n();
  const go = useNavigate();
  const start = useChange<{ id: string }>(({ id }) => void go(`/translations/${id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const language = formValues(e.currentTarget)["language"] ?? "";
    start.mutate(() =>
      unwrap(client.POST("/api/versions/{version_id}/translations", { params: { path: { version_id: version.id } }, body: { language } })),
    );
  };
  return (
    <Panel title={t("tr.list")}>
      {version.translations.length === 0 && <p>{t("tr.none")}</p>}
      <ul className="grid gap-2">
        {version.translations.map((x) => (
          <li key={x.id} className="flex flex-wrap items-center gap-2">
            <Link to={`/translations/${x.id}`} className="content-center max-lg:min-h-11">
              <LanguageName code={x.language} />
            </Link>
            <StateTag state={x.state} />
            {x.state !== "approved" && x.state !== "withdrawn" && <Tag kind="strong">{t("tr.needsReview")}</Tag>}
          </li>
        ))}
      </ul>
      {version.actions.includes("translate") && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={submit}>
          <LanguageSelect name="language" label={t("tr.into")} without={[version.language]} />
          <Button type="submit" busy={start.isPending}>
            {t("tr.start")}
          </Button>
        </form>
      )}
      <ErrorNotice error={start.error} />
    </Panel>
  );
}

export function Decisions({ rows }: { rows: Schemas["DecisionOut"][] }) {
  const { t } = useI18n();
  return (
    <Panel title={t("review.history")}>
      {rows.length === 0 && <p>{t("review.noHistory")}</p>}
      <ol className="grid gap-2">
        {rows.map((d, i) => (
          <li key={i}>
            <Tag kind={d.decision === "approved" ? "good" : "bad"}>{t(d.decision === "approved" ? "review.approved" : "review.returned")}</Tag>{" "}
            {named(t, "task", d.kind)}, <bdi>{d.name}</bdi>, {dateTime(d.at, "en")}, {t("review.round", { round: d.round }).toLowerCase()}
            {d.note && <p className="ms-3">{d.note}</p>}
          </li>
        ))}
      </ol>
    </Panel>
  );
}

export function Comments({ versionId, blocks, comments, language }: { versionId: string; blocks: { key: string }[]; comments: Schemas["CommentOut"][]; language?: string }) {
  const { t } = useI18n();
  const change = useChange<unknown>();
  const [body, setBody] = useState("");
  const [about, setAbout] = useState("");
  const nameOf = (key: string | null | undefined) => {
    const at = blocks.findIndex((b) => b.key === key);
    return at < 0 ? t("comments.whole") : t("version.number", { number: at + 1 });
  };
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    change.mutate(
      () =>
        unwrap(
          client.POST("/api/versions/{version_id}/comments", {
            params: { path: { version_id: versionId } },
            body: { body, block_key: about || null, ...(language ? { language } : {}) },
          }),
        ),
      { onSuccess: () => setBody("") },
    );
  };
  return (
    <Panel title={t("comments.title")}>
      {comments.length === 0 && <p>{t("comments.none")}</p>}
      <ul className="grid gap-3">
        {comments.map((c) => (
          <li key={c.id} className={c.resolved_at ? "text-muted" : ""}>
            <p className="text-sm">
              <bdi className="font-semibold">{c.name}</bdi>, {nameOf(c.block_key)}, {dateTime(c.created_at, "en")}
              {c.resolved_at && `, ${t("comments.resolved").toLowerCase()}`}
            </p>
            <p dir="auto">{c.body}</p>
            {!c.resolved_at && (
              <Button
                className="mt-1"
                busy={change.isPending}
                onClick={() => change.mutate(() => unwrap(client.POST("/api/comments/{comment_id}/resolve", { params: { path: { comment_id: c.id } } })))}
              >
                {t("comments.resolve")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <form className="grid gap-3" onSubmit={submit}>
        <SelectField label={t("comments.about")} value={about} onChange={(e) => setAbout(e.target.value)}>
          <option value="">{t("comments.whole")}</option>
          {blocks.map((b) => (
            <option key={b.key} value={b.key}>
              {nameOf(b.key)}
            </option>
          ))}
        </SelectField>
        <TextArea label={t("comments.add")} value={body} maxLength={2000} required onChange={(e) => setBody(e.target.value)} />
        <ErrorNotice error={change.error} />
        <div>
          <Button type="submit" busy={change.isPending}>
            {t("comments.add")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function Facts({ version, children }: { version: Version; children: ReactNode }) {
  const { t } = useI18n();
  const go = useNavigate();
  const guide = useGuide(version.guide_id);
  return (
    <Panel>
      <div className="flex flex-wrap items-center gap-2">
        <StateTag state={version.state} />
        <RiskTag risk={version.risk} />
        {version.minor && <Tag>{t("version.minor")}</Tag>}
        <span className="text-muted">
          <LanguageName code={version.language} />, <bdi>{version.guide_key}</bdi>
        </span>
      </div>
      {version.effective_from && (
        <p>
          {t("version.effective", { from: dateTime(version.effective_from, "en") })}
          {version.effective_to && ` ${t("version.until", { to: dateTime(version.effective_to, "en") })}`}
        </p>
      )}
      {version.stop_reason && <p>{t("version.stopped", { reason: version.stop_reason })}</p>}
      <div className="flex flex-wrap items-end gap-2">
        {guide.data && guide.data.versions.length > 1 && (
          <SelectField label={t("version.other")} value={version.id} onChange={(e) => void go(`/versions/${e.target.value}`)}>
            {guide.data.versions.map((v) => (
              <option key={v.id} value={v.id}>
                {v.number}: {named(t, "state", v.state)}
              </option>
            ))}
          </SelectField>
        )}
        {children}
      </div>
    </Panel>
  );
}

function View({ version }: { version: Version }) {
  const { t } = useI18n();
  const { can } = useMe();
  const go = useNavigate();
  const [open, setOpen] = useState<"" | "risk" | "impact" | "reach" | "discard" | "publish" | Stop>("");
  const [dirty, setDirty] = useState(false);
  const onDirty = useCallback((d: boolean) => setDirty(d), []);
  const guide = useGuide(version.guide_id);
  const step = useStep<Version>("version", version.id);
  const other = useChange<{ id: string } | undefined>((made) => void go(made ? `/versions/${made.id}` : "/guides"));
  const checked = useChange<unknown>();
  const may = (a: string) => version.actions.includes(a);
  const params = { path: { version_id: version.id } };
  const show = (what: typeof open) => {
    step.reset();
    setOpen(what);
  };
  const editing = may("edit");
  const live = guide.data?.versions.some((v) => ["published", "suspended"].includes(v.state));
  const unfinished = guide.data?.versions.some((v) => ["draft", "in_review"].includes(v.state));
  return (
    <Page key={version.id} title={version.title || version.guide_key}>
      {!open && <ErrorNotice error={step.error ?? other.error ?? checked.error} />}
      <Facts version={version}>
        <Button onClick={() => show("impact")}>{t("impact.show")}</Button>
        {can("version.review") && ["published", "suspended", "withdrawn", "superseded"].includes(version.state) && (
          <Button onClick={() => show("reach")}>{t("reach.show")}</Button>
        )}
        {(editing || may("lower_risk")) && (
          <Button disabled={dirty} onClick={() => show("risk")}>
            {t("version.riskChange")}
          </Button>
        )}
        {can("draft.edit") && live && unfinished === false && (
          <Button
            busy={other.isPending}
            onClick={() => other.mutate(() => unwrap(client.POST("/api/guides/{guide_id}/versions", { params: { path: { guide_id: version.guide_id } } })))}
          >
            {t("version.new")}
          </Button>
        )}
        {live && (
          <>
            <Link className="btn" to={`/preview/${version.guide_key}`}>
              {t("version.preview")}
            </Link>
            <Link className="btn" to={`/guides/${version.guide_id}/media?version=${version.id}`}>
              {t("media.open")}
            </Link>
          </>
        )}
        {may("resume") && (
          <Button busy={step.isPending} onClick={() => step.mutate(() => unwrap(client.POST("/api/versions/{version_id}/resume", { params })))}>
            {t("review.resume")}
          </Button>
        )}
        {may("suspend") && <Button onClick={() => show("suspend")}>{t("review.suspend")}</Button>}
        {may("withdraw") && (
          <Button kind="danger" onClick={() => show("withdraw")}>
            {t("review.withdraw")}
          </Button>
        )}
        {may("discard") && (
          <Button kind="danger" onClick={() => show("discard")}>
            {t("version.discard")}
          </Button>
        )}
      </Facts>
      {version.newer_source_id && (
        <Notice>
          <p>
            {t("version.sourceNew")} <Link to={`/documents/${version.newer_source_id}`}>{t("docs.openNewer")}</Link>
          </p>
          {version.source_changed && can("version.review") && (
            <Button
              className="mt-2"
              busy={checked.isPending}
              onClick={() => checked.mutate(() => unwrap(client.POST("/api/guides/{guide_id}/source-checked", { params: { path: { guide_id: version.guide_id } } })))}
            >
              {t("version.sourceOk")}
            </Button>
          )}
        </Notice>
      )}
      {editing ? <Editor version={version} onDirty={onDirty} /> : <Reader version={version} />}
      {may("submit") && <SubmitPanel version={version} step={step} dirty={dirty} />}
      {version.state === "in_review" && <DecisionPanel key={version.next_role} version={version} step={step} onPublish={() => show("publish")} />}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="grid gap-4">
          <Translations version={version} />
          <Decisions rows={version.decisions} />
        </div>
        <Comments versionId={version.id} blocks={version.blocks} comments={version.comments.filter((c) => c.language === version.language)} />
      </div>
      {open === "risk" && <RiskDialog version={version} step={step} onClose={() => show("")} />}
      {open === "reach" && (
        <Dialog wide title={t("reach.show")} onClose={() => show("")}>
          <Reach versionId={version.id} />
        </Dialog>
      )}
      {open === "impact" && (
        <Dialog wide title={t("impact.title")} onClose={() => show("")}>
          <Impact versionId={version.id} />
        </Dialog>
      )}
      {(open === "publish" || open === "withdraw" || open === "suspend") && (
        <ConfirmDialog version={version} step={step} what={open} onClose={() => show("")} />
      )}
      {open === "discard" && (
        <Dialog title={t("version.discard")} onClose={() => show("")}>
          <div className="grid gap-4">
            <p>{t("version.discardSure")}</p>
            <ErrorNotice error={other.error} />
            <div>
              <Button
                kind="danger"
                busy={other.isPending}
                onClick={() =>
                  other.mutate(() =>
                    unwrap(client.DELETE("/api/versions/{version_id}", { params: { ...params, query: { row_version: version.row_version } } })),
                  )
                }
              >
                {t("version.discard")}
              </Button>
            </div>
          </div>
        </Dialog>
      )}
    </Page>
  );
}

export function Component() {
  const { versionId = "" } = useParams();
  const { t } = useI18n();
  const version = useVersion(versionId);
  if (version.data) return <View key={version.data.id} version={version.data} />;
  return <Page title={t("guides.title")}>{version.error ? <ErrorNotice error={version.error} onRetry={() => void version.refetch()} /> : <Loading />}</Page>;
}
