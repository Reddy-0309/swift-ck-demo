import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, Table, Tag, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { In, LanguageName, LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useTerms } from "./data";

type Term = Schemas["TermOut"];

function TermDialog({ term, onClose }: { term?: Term; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = {
      source_language: v["source"] ?? "en", language: v["language"] ?? "hi", term: v["term"] ?? "", translation: v["translation"] ?? "",
      note: v["note"] ?? "", row_version: term?.row_version ?? 0,
    };
    if (save.isPending) return;
    save.mutate(() => (term ? unwrap(client.PUT("/api/glossary/{term_id}", { params: { path: { term_id: term.id } }, body })) : unwrap(client.POST("/api/glossary", { body }))));
  };
  return (
    <Dialog title={term ? term.term : t("glossary.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <div className="grid gap-4 sm:grid-cols-2">
          <LanguageSelect name="source" label={t("loc.source")} defaultValue={term?.source_language ?? "en"} />
          <LanguageSelect name="language" label={t("loc.target")} defaultValue={term?.language ?? "hi"} />
        </div>
        <TextField name="term" label={t("glossary.term")} defaultValue={term?.term} required maxLength={200} dir="auto" />
        <TextField name="translation" label={t("glossary.translation")} hint={t("glossary.translationHint")} defaultValue={term?.translation} required maxLength={200} dir="auto" />
        <TextField name="note" label={t("glossary.note")} defaultValue={term?.note} maxLength={500} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(term ? "app.save" : "glossary.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Glossary() {
  const { t } = useI18n();
  const { can } = useMe();
  const list = useTerms();
  const [open, setOpen] = useState<Term | "add" | null>(null);
  const change = useChange<unknown>();
  const params = (x: Term) => ({ path: { term_id: x.id } });
  return (
    <Panel title={t("loc.glossary")}>
      <p className="max-w-prose">{t("glossary.help")}</p>
      {can("language.draft") && (
        <div>
          <Button onClick={() => setOpen("add")}>{t("glossary.add")}</Button>
        </div>
      )}
      <ErrorNotice error={change.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("glossary.none")}</Notice>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("loc.glossary")}
          rows={list.data}
          rowKey={(x) => x.id}
          columns={[
            { label: t("glossary.term"), cell: (x) => <In language={x.source_language}>{x.term}</In> },
            { label: t("people.language"), cell: (x) => <LanguageName code={x.language} /> },
            { label: t("glossary.translation"), cell: (x) => <In language={x.language}>{x.translation}</In> },
            { label: t("glossary.note"), cell: (x) => x.note },
            { label: t("projects.status"), cell: (x) => <Tag kind={x.locked ? "good" : "plain"}>{x.locked ? t("glossary.lockedBy", { by: x.locked_by ?? "" }) : t("glossary.open")}</Tag> },
            {
              label: t("orgs.actions"),
              cell: (x) => (
                <span className="flex flex-wrap gap-2">
                  {can("language.approve") && (
                    <Button
                      aria-label={t(x.locked ? "glossary.unlockNamed" : "glossary.lockNamed", { name: x.term })}
                      onClick={() => change.mutate(() => unwrap(client.PUT("/api/glossary/{term_id}/lock", { params: params(x), body: { locked: !x.locked, row_version: x.row_version } })))}
                    >
                      {t(x.locked ? "glossary.unlock" : "glossary.lock")}
                    </Button>
                  )}
                  {can("language.draft") && !x.locked && (
                    <>
                      <Button aria-label={t("tasks.changeNamed", { name: x.term })} onClick={() => setOpen(x)}>
                        {t("tasks.change")}
                      </Button>
                      <Button
                        aria-label={t("courses.remove", { name: x.term })}
                        onClick={() => {
                          if (confirm(t("glossary.removeSure", { name: x.term }))) {
                            change.mutate(() => unwrap(client.DELETE("/api/glossary/{term_id}", { params: { ...params(x), query: { row_version: x.row_version } } })));
                          }
                        }}
                      >
                        {t("assets.remove")}
                      </Button>
                    </>
                  )}
                </span>
              ),
            },
          ]}
        />
      )}
      {open && <TermDialog {...(open === "add" ? {} : { term: open })} onClose={() => setOpen(null)} />}
    </Panel>
  );
}
