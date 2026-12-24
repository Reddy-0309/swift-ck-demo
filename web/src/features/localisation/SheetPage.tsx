import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import { useChange } from "@/features/knowledge/data";
import { In, Isolated, LanguageName } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { languageName, named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { saveFile, useSheet, type Entry, type Sheet } from "./data";

type Moved = Schemas["StringsMoved"];
const STATES = ["not_started", "in_progress", "in_review", "outdated", "approved"] as const;
const PAGE = 50;

function Problems({ entry }: { entry: Entry }) {
  const { t } = useI18n();
  return entry.problems
    .filter((p) => p.code !== "empty")
    .map((p, i) => (
      <Notice key={i} kind="error">
        <p>{named(t, "problem", p.code)}</p>
        {p.expected.length > 0 && (
          <p>
            {t("loc.expected")} <bdi className="font-semibold">{p.expected.join(", ")}</bdi>
          </p>
        )}
        {p.found.length > 0 && (
          <p>
            {t("loc.found")} <bdi className="font-semibold">{p.found.join(", ")}</bdi>
          </p>
        )}
      </Notice>
    ));
}

function StringRow({ sheet, entry }: { sheet: Sheet; entry: Entry }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [text, setText] = useState(entry.text);
  const [back, setBack] = useState(false);
  const save = useChange<unknown>();
  const decide = useChange<Moved>(() => setBack(false));
  const path = { table_id: sheet.id, language: sheet.language };
  const changed = text !== entry.text;
  const write = () =>
    save.mutate(() =>
      unwrap(client.PUT("/api/strings/{entry_id}/{language}", { params: { path: { entry_id: entry.id, language: sheet.language } }, body: { text, row_version: entry.row_version } })),
    );
  const send = (approve: boolean, note = "") =>
    decide.mutate(() => unwrap(client.POST("/api/string-tables/{table_id}/{language}/decision", { params: { path }, body: { approve, note, ids: [entry.id] } })));
  return (
    <li className="grid gap-3 py-4">
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <Tag kind={entry.state === "approved" ? "good" : entry.state === "outdated" ? "bad" : "strong"}>{t(`string.${entry.state}`)}</Tag>
        {entry.hazard && <Tag kind="bad">{t("loc.hazard")}</Tag>}
        <span className="text-muted">{entry.context}</span>
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <p className="font-semibold">
            <LanguageName code={sheet.source_language} />
          </p>
          <p lang={sheet.source_language} dir={direction(sheet.source_language)} className="whitespace-pre-line">
            {entry.source}
          </p>
          {entry.old_source !== null && (
            <p className="mt-2 text-sm">
              {t("loc.before")}{" "}
              <del lang={sheet.source_language}>{entry.old_source}</del>
            </p>
          )}
        </div>
        {can("language.draft") ? (
          <TextArea
            label={languageName(sheet.language)}
            aria-label={t("loc.translationOf", { language: languageName(sheet.language), text: entry.source.slice(0, 80) })}
            lang={sheet.language}
            dir={direction(sheet.language)}
            value={text}
            maxLength={10_000}
            onChange={(e) => setText(e.target.value)}
          />
        ) : (
          <div>
            <p className="font-semibold">
              <LanguageName code={sheet.language} />
            </p>
            <p lang={sheet.language} dir={direction(sheet.language)} className="whitespace-pre-line">
              <Isolated text={entry.text} language={sheet.language} />
            </p>
          </div>
        )}
      </div>
      {entry.note && <Notice>{t("loc.reviewer", { note: entry.note })}</Notice>}
      <Problems entry={entry} />
      <ErrorNotice error={save.error ?? decide.error} />
      {decide.data?.blocked ? <Notice kind="error">{t("loc.blocked", { n: decide.data.blocked })}</Notice> : null}
      <div className="flex flex-wrap gap-2">
        {changed && (
          <Button kind="primary" busy={save.isPending} onClick={write}>
            {t("app.save")}
          </Button>
        )}
        {/* An outdated translation can still be right. Saving it again says so. */}
        {!changed && entry.state === "outdated" && can("language.draft") && (
          <Button busy={save.isPending} onClick={write}>
            {t("loc.stillRight")}
          </Button>
        )}
        {!changed && entry.may_approve && entry.state === "in_review" && (
          <>
            <Button kind="primary" busy={decide.isPending} onClick={() => send(true)}>
              {t("loc.approve")}
            </Button>
            <Button onClick={() => setBack(true)}>{t("loc.sendBack")}</Button>
          </>
        )}
      </div>
      {back && (
        <Dialog title={t("loc.sendBack")} onClose={() => setBack(false)}>
          <form
            className="grid gap-4"
            onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
              e.preventDefault();
              send(false, formValues(e.currentTarget)["note"]);
            }}
          >
            <TextArea name="note" label={t("loc.whyBack")} required maxLength={1000} />
            <div>
              <Button type="submit" kind="primary" busy={decide.isPending}>
                {t("loc.sendBack")}
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </li>
  );
}

function Strings({ sheet }: { sheet: Sheet }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [state, setState] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const move = useChange<Moved>();
  const params = { path: { table_id: sheet.id, language: sheet.language } };
  const wanted = query.trim().toLowerCase();
  const found = sheet.strings.filter(
    (s) => (!state || (state === "problems" ? s.problems.some((p) => p.code !== "empty") : s.state === state)) && `${s.source} ${s.text}`.toLowerCase().includes(wanted),
  );
  const pages = Math.max(1, Math.ceil(found.length / PAGE));
  const at = Math.min(page, pages - 1);
  const count = (s: string) => sheet.strings.filter((x) => x.state === s).length;
  const ready = sheet.strings.filter((s) => s.state === "in_review" && s.may_approve && !s.problems.length).length;
  return (
    <Panel title={t("loc.stringsTitle")}>
      <div className="flex flex-wrap gap-3">
        {can("language.draft") && count("in_progress") > 0 && (
          <Button
            kind="primary"
            busy={move.isPending}
            onClick={() => move.mutate(() => unwrap(client.POST("/api/string-tables/{table_id}/{language}/submit", { params, body: {} })))}
          >
            {t("loc.submit", { n: count("in_progress") })}
          </Button>
        )}
        {ready > 0 && (
          <Button
            busy={move.isPending}
            onClick={() => {
              if (confirm(t("loc.approveSure", { n: ready }))) {
                move.mutate(() => unwrap(client.POST("/api/string-tables/{table_id}/{language}/decision", { params, body: { approve: true, note: "" } })));
              }
            }}
          >
            {t("loc.approveAll", { n: ready })}
          </Button>
        )}
        {can("language.draft") && count("approved") > 0 && (
          <Button busy={move.isPending} onClick={() => move.mutate(() => unwrap(client.POST("/api/string-tables/{table_id}/{language}/voice", { params, body: {} })))}>
            {t("loc.queueVoice")}
          </Button>
        )}
      </div>
      <ErrorNotice error={move.error} />
      {move.data && <Notice kind={move.data.blocked ? "info" : "done"}>{t("loc.moved", { n: move.data.moved, blocked: move.data.blocked })}</Notice>}
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          label={t("loc.show")}
          value={state}
          onChange={(e) => {
            setState(e.target.value);
            setPage(0);
          }}
        >
          <option value="">{t("loc.all")}</option>
          {STATES.map((s) => (
            <option key={s} value={s}>
              {t(`string.${s}`)} ({count(s)})
            </option>
          ))}
          <option value="problems">{t("loc.withProblems")}</option>
        </SelectField>
        <TextField
          type="search"
          label={t("courses.find")}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setPage(0);
          }}
        />
      </div>
      {found.length === 0 && <p>{t("loc.noStrings")}</p>}
      <ul className="divide-y divide-line">
        {found.slice(at * PAGE, (at + 1) * PAGE).map((s) => (
          <StringRow key={`${s.id}-${s.row_version}`} sheet={sheet} entry={s} />
        ))}
      </ul>
      {pages > 1 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled={at === 0} onClick={() => setPage(at - 1)}>
            {t("source.previous")}
          </Button>
          <span role="status">{t("source.pageOf", { page: at + 1, total: pages })}</span>
          <Button disabled={at === pages - 1} onClick={() => setPage(at + 1)}>
            {t("source.next")}
          </Button>
        </div>
      )}
    </Panel>
  );
}

function Culture({ sheet }: { sheet: Sheet }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [open, setOpen] = useState<Sheet["culture"][number] | null>(null);
  const save = useChange<unknown>(() => setOpen(null));
  const set = (code: Sheet["culture"][number]["code"], state: "ok" | "issue", note: string) =>
    save.mutate(() =>
      unwrap(client.PUT("/api/string-tables/{table_id}/{language}/culture/{code}", { params: { path: { table_id: sheet.id, language: sheet.language, code } }, body: { state, note } })),
    );
  return (
    <Panel title={t("loc.culture")}>
      <p className="max-w-prose">{t("culture.help")}</p>
      {!open && <ErrorNotice error={save.error} />}
      <ul className="divide-y divide-line">
        {sheet.culture.map((c) => (
          <li key={c.code} className="flex flex-wrap items-center justify-between gap-3 py-3">
            <div className="min-w-0">
              <p className="flex flex-wrap gap-2">
                <strong>{t(`culture.${c.code}`)}</strong>
                <Tag kind={c.state === "ok" ? "good" : c.state ? "bad" : "strong"}>{t(c.state === "ok" ? "culture.ok" : c.state ? "culture.issue" : "checkState.open")}</Tag>
              </p>
              {c.note && <p>{c.note}</p>}
              {c.by && <p className="text-sm text-muted">{c.by}</p>}
            </div>
            {can("language.approve") && (
              <div className="flex gap-2">
                <Button aria-label={t("culture.okNamed", { name: t(`culture.${c.code}`) })} aria-pressed={c.state === "ok"} busy={save.isPending} onClick={() => set(c.code, "ok", "")}>
                  {t("culture.ok")}
                </Button>
                <Button aria-label={t("culture.issueNamed", { name: t(`culture.${c.code}`) })} aria-pressed={c.state === "issue"} onClick={() => setOpen(c)}>
                  {t("culture.issue")}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {open && (
        <Dialog title={t(`culture.${open.code}`)} onClose={() => setOpen(null)}>
          <form
            className="grid gap-4"
            onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
              e.preventDefault();
              set(open.code, "issue", formValues(e.currentTarget)["note"] ?? "");
            }}
          >
            <ErrorNotice error={save.error} />
            <TextArea name="note" label={t("culture.what")} defaultValue={open.note} required maxLength={1000} />
            <div>
              <Button type="submit" kind="primary" busy={save.isPending}>
                {t("app.save")}
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </Panel>
  );
}

const TYPES = { xliff: "application/xliff+xml", csv: "text/csv", vtt: "text/vtt", srt: "application/x-subrip" } as const;

function Files({ sheet }: { sheet: Sheet }) {
  const { t } = useI18n();
  const { can } = useMe();
  const path = { table_id: sheet.id, language: sheet.language };
  const [done, setDone] = useState<Schemas["Imported"] | null>(null);
  const get = useChange<unknown>();
  const put = useChange<Schemas["Imported"]>(setDone);
  const formats = sheet.kind === "captions" ? (["xliff", "csv", "vtt", "srt"] as const) : (["xliff", "csv"] as const);
  const fetchFile = (format: (typeof formats)[number]) =>
    get.mutate(async () => {
      const file = await unwrap(client.GET("/api/string-tables/{table_id}/{language}/file", { params: { path, query: { format } } }));
      saveFile(file.filename, file.text, TYPES[format]);
    });
  return (
    <Panel title={t("loc.files")}>
      <p className="max-w-prose">{t("loc.filesHelp")}</p>
      <ErrorNotice error={get.error ?? put.error} />
      <div className="flex flex-wrap gap-3">
        {formats.map((f) => (
          <Button key={f} busy={get.isPending} onClick={() => fetchFile(f)}>
            {t("loc.download", { format: f === "xliff" ? "XLIFF" : f.toUpperCase() })}
          </Button>
        ))}
      </div>
      {can("language.draft") && (
        <TextField
          type="file"
          accept=".xlf,.xliff,.csv"
          label={t("loc.upload")}
          hint={t("loc.uploadHint")}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (!file || put.isPending) return;
            const format = file.name.toLowerCase().endsWith(".csv") ? ("csv" as const) : ("xliff" as const);
            put.mutate(async () => unwrap(client.POST("/api/string-tables/{table_id}/{language}/file", { params: { path }, body: { format, text: await file.text() } })));
          }}
        />
      )}
      {done && <Notice kind="done">{t("loc.imported", { ...done })}</Notice>}
    </Panel>
  );
}

const VIEWS = ["strings", "culture", "files"] as const;

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { tableId = "", language = "" } = useParams();
  const view = useView(VIEWS);
  const found = useSheet(tableId, language);
  const apply = useChange<Schemas["Applied"]>();
  const sheet = found.data;
  if (!sheet) {
    return (
      <Page title={t("nav.localisation")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  const course = apply.data?.course_id ?? sheet.course_id;
  return (
    <Page
      title={`${sheet.title}: ${languageName(sheet.language)}`}
      actions={
        sheet.kind !== "manual" &&
        can("course.manage") && (
          <Button
            kind="primary"
            disabled={!sheet.complete}
            busy={apply.isPending}
            onClick={() => apply.mutate(() => unwrap(client.POST("/api/string-tables/{table_id}/{language}/apply", { params: { path: { table_id: sheet.id, language: sheet.language } } })))}
          >
            {t(sheet.kind === "captions" ? "loc.makeCaptions" : "loc.makeCourse")}
          </Button>
        )
      }
    >
      <p>
        <Link to="/localisation">{t("nav.localisation")}</Link>
      </p>
      <p>
        <In language={sheet.source_language}>{languageName(sheet.source_language)}</In> {t("loc.to")} <In language={sheet.language}>{languageName(sheet.language)}</In>
      </p>
      <ErrorNotice error={apply.error} />
      {apply.data && !apply.data.done && <Notice kind="error">{t("loc.notDone")}</Notice>}
      {apply.data?.done && <Notice kind="done">{t(sheet.kind === "captions" ? "loc.captionsMade" : "loc.courseMade")}</Notice>}
      {course && can("course.manage") && (
        <p>
          <Link to={`/courses/${course}`}>{t("loc.openCourse")}</Link>
        </p>
      )}
      {!sheet.complete && <Notice>{t("loc.incomplete")}</Notice>}
      <Views label={t("projects.parts")} now={view} views={[["strings", "loc.stringsTitle"], ["culture", "loc.culture"], ["files", "loc.files"]]} />
      {view === "strings" && <Strings sheet={sheet} />}
      {view === "culture" && <Culture sheet={sheet} />}
      {view === "files" && <Files sheet={sheet} />}
    </Page>
  );
}
