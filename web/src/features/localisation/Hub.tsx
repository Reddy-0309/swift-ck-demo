import { useState, type SyntheticEvent } from "react";
import { Link } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextField } from "@/design/ui";
import { useCourses, useVideos } from "@/features/courses/data";
import { Picker, useView, Views } from "@/features/courses/parts";
import { useChange } from "@/features/knowledge/data";
import { LanguageName, LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { CONTENT_LANGUAGES, languageName } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useTables, type StringTable } from "./data";
import { Glossary } from "./Glossary";
import { VoiceQueue } from "./Voice";

type Kind = Schemas["TableNew"]["kind"];
const LANGUAGES = Object.keys(CONTENT_LANGUAGES).map((id) => ({ id, name: languageName(id) }));

function NewTable({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const { can } = useMe();
  const kinds: Kind[] = can("course.manage") ? ["course", "captions", "manual"] : ["manual"];
  const [kind, setKind] = useState<Kind>(kinds[0] ?? "manual");
  const [languages, setLanguages] = useState<string[]>([]);
  const make = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    if (make.isPending || !languages.length) return;
    make.mutate(async () =>
      unwrap(
        client.POST("/api/string-tables", {
          body: {
            title: v["title"] ?? "", kind, languages,
            course_id: kind === "course" ? (v["course"] ?? null) : null,
            video_id: kind === "captions" ? (v["video"] ?? null) : null,
            source_language: kind === "course" ? null : (v["source"] ?? "en"),
            csv: kind === "manual" && file instanceof File ? await file.text() : null,
          },
        }),
      ),
    );
  };
  return (
    <Dialog title={t("loc.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={make.error} />
        <TextField name="title" label={t("courses.name")} required maxLength={200} />
        <SelectField label={t("loc.what")} value={kind} onChange={(e) => setKind(kinds.find((k) => k === e.target.value) ?? "manual")}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {t(`loc.kind.${k}`)}
            </option>
          ))}
        </SelectField>
        {kind === "course" && <CourseSelect />}
        {kind === "captions" && <VideoSelect />}
        {kind !== "course" && <LanguageSelect name="source" label={t("loc.source")} defaultValue="en" />}
        {kind === "manual" && <TextField name="file" type="file" accept=".csv" label={t("studio.file")} hint={t("loc.csvHint")} required />}
        <Picker label={t("loc.into")} options={LANGUAGES} chosen={languages} onChange={setLanguages} />
        <div>
          <Button type="submit" kind="primary" busy={make.isPending} disabled={!languages.length}>
            {t("loc.new")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function CourseSelect() {
  const { t } = useI18n();
  const list = useCourses();
  if (list.error) return <ErrorNotice error={list.error} />;
  return (
    <SelectField name="course" label={t("loc.kind.course")} required>
      <option value="">{t("intake.choose")}</option>
      {list.data?.map((c) => (
        <option key={c.id} value={c.id}>
          {c.title} ({c.code})
        </option>
      ))}
    </SelectField>
  );
}

function VideoSelect() {
  const { t } = useI18n();
  const list = useVideos();
  if (list.error) return <ErrorNotice error={list.error} />;
  return (
    <SelectField name="video" label={t("build.video")} hint={t("loc.videoHint")} required>
      <option value="">{t("intake.choose")}</option>
      {list.data
        ?.filter((v) => v.captions.length > 0)
        .map((v) => (
          <option key={v.id} value={v.id}>
            {v.title}
          </option>
        ))}
    </SelectField>
  );
}

function AddLanguage({ table, onClose }: { table: StringTable; onClose: () => void }) {
  const { t } = useI18n();
  const now = table.languages.map((l) => l.language);
  const [languages, setLanguages] = useState(now);
  const save = useChange<unknown>(onClose);
  return (
    <Dialog title={t("loc.languagesOf", { name: table.title })} onClose={onClose}>
      <div className="grid gap-4">
        <ErrorNotice error={save.error} />
        <Picker label={t("loc.into")} options={LANGUAGES.filter((l) => l.id !== table.source_language)} chosen={languages} onChange={setLanguages} />
        <div>
          <Button
            kind="primary"
            busy={save.isPending}
            disabled={!languages.length}
            onClick={() =>
              save.mutate(() =>
                unwrap(client.PUT("/api/string-tables/{table_id}/languages", { params: { path: { table_id: table.id } }, body: { languages, row_version: table.row_version } })),
              )
            }
          >
            {t("app.save")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function TableCard({ table }: { table: StringTable }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [open, setOpen] = useState<"languages" | null>(null);
  const read = useChange<Schemas["Refreshed"]>();
  const params = { path: { table_id: table.id } };
  const again = (file: File | null) =>
    read.mutate(async () =>
      file
        ? unwrap(client.PUT("/api/string-tables/{table_id}/source", { params, body: { csv: await file.text() } }))
        : unwrap(client.POST("/api/string-tables/{table_id}/refresh", { params })),
    );
  return (
    <Panel title={table.title}>
      <p className="text-muted">
        {t(table.kind === "course" ? "loc.kind.course" : table.kind === "captions" ? "loc.kind.captions" : "loc.kind.manual")}, <LanguageName code={table.source_language} />,{" "}
        {t("loc.strings", { n: table.strings })}
      </p>
      <Table
        caption={t("loc.progressOf", { name: table.title })}
        rows={table.languages}
        rowKey={(l) => l.language}
        columns={[
          {
            label: t("people.language"),
            cell: (l) => (
              <Link to={`/localisation/${table.id}/${l.language}`} className="font-semibold">
                <LanguageName code={l.language} />
              </Link>
            ),
          },
          { label: t("string.not_started"), cell: (l) => l.not_started },
          { label: t("string.in_progress"), cell: (l) => l.in_progress },
          { label: t("string.in_review"), cell: (l) => l.in_review },
          { label: t("string.outdated"), cell: (l) => (l.outdated ? <Tag kind="bad">{l.outdated}</Tag> : 0) },
          { label: t("string.approved"), cell: (l) => t("projects.of", { n: l.approved, all: table.strings }) },
        ]}
      />
      <ErrorNotice error={read.error} />
      {read.data && <Notice kind="done">{t("loc.read", { added: read.data.added, changed: read.data.changed, removed: read.data.removed })}</Notice>}
      {can("language.draft") && (
        <div className="flex flex-wrap items-end gap-3">
          <Button onClick={() => setOpen("languages")}>{t("loc.languages")}</Button>
          {table.kind === "manual" ? (
            <TextField type="file" accept=".csv" label={t("loc.newFile")} onChange={(e) => again(e.target.files?.[0] ?? null)} />
          ) : (
            <Button busy={read.isPending} onClick={() => again(null)}>
              {t("loc.readAgain")}
            </Button>
          )}
        </div>
      )}
      {open === "languages" && <AddLanguage table={table} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

function Tables() {
  const { t } = useI18n();
  const list = useTables();
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  if (!list.data.length) return <Notice>{t("loc.none")}</Notice>;
  return list.data.map((x) => <TableCard key={x.id} table={x} />);
}

const VIEWS = ["tables", "glossary", "voice"] as const;

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const view = useView(VIEWS);
  const [adding, setAdding] = useState(false);
  return (
    <Page
      title={t("nav.localisation")}
      actions={
        view === "tables" &&
        can("language.draft") && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("loc.new")}
          </Button>
        )
      }
    >
      <Views label={t("projects.parts")} now={view} views={[["tables", "loc.tables"], ["glossary", "loc.glossary"], ["voice", "loc.voice"]]} />
      {view === "tables" && <Tables />}
      {view === "glossary" && <Glossary />}
      {view === "voice" && <VoiceQueue />}
      {adding && <NewTable onClose={() => setAdding(false)} />}
    </Page>
  );
}
