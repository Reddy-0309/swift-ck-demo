import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { same } from "@/lib/draft";
import { useI18n } from "@/lib/i18n";
import { useUnsaved } from "@/lib/useUnsaved";
import type { Question } from "./data";
import { moved, RowTools } from "./parts";
import { newQuestion, QuestionEditor } from "./QuestionEditor";

type Bank = Schemas["BankOut"];
interface Row {
  id: string;
  question: Question;
}
const draftOf = (bank: Bank) => ({
  title: bank.title,
  language: bank.language,
  rows: bank.questions.map((q, i): Row => ({ id: String(i), question: { ...q, kind: q.kind as Question["kind"] } })),
});

function Editor({ bank }: { bank: Bank }) {
  const { t } = useI18n();
  const [version, setVersion] = useState(bank.row_version);
  const [start, setStart] = useState(() => draftOf(bank));
  const [draft, setDraft] = useState(start);
  const dirty = !same(draft, start);
  useUnsaved(dirty);
  const save = useChange<Bank>((now) => {
    setVersion(now.row_version);
    setStart(draft);
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = { title: draft.title, language: draft.language, row_version: version, questions: draft.rows.map((r) => r.question) };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/question-banks/{bank_id}", { params: { path: { bank_id: bank.id } }, body })));
  };
  const setRows = (rows: Row[]) => setDraft({ ...draft, rows });
  return (
    <form className="grid gap-5" onSubmit={submit}>
      <Panel>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField required maxLength={200} label={t("courses.name")} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
          <LanguageSelect label={t("courses.language")} value={draft.language} onChange={(e) => setDraft({ ...draft, language: e.target.value })} />
        </div>
        <p className="text-muted">{t("banks.frozen")}</p>
      </Panel>
      {draft.rows.map((r, i) => {
        const name = t("banks.question", { n: i + 1 });
        return (
          <Panel key={r.id}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2>{name}</h2>
              <RowTools
                name={name}
                first={i === 0}
                last={i === draft.rows.length - 1}
                onMove={(by) => setRows(moved(draft.rows, i, by))}
                onRemove={() => setRows(draft.rows.filter((x) => x.id !== r.id))}
              />
            </div>
            <QuestionEditor question={r.question} language={draft.language} onChange={(question) => setRows(draft.rows.map((x) => (x.id === r.id ? { ...x, question } : x)))} />
          </Panel>
        );
      })}
      <ErrorNotice error={save.error} />
      {save.isSuccess && !dirty && <Notice kind="done">{t("app.saved")}</Notice>}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("app.save")}
        </Button>
        <Button onClick={() => setRows([...draft.rows, { id: crypto.randomUUID(), question: newQuestion() }])}>{t("banks.add")}</Button>
      </div>
    </form>
  );
}

export function Component() {
  const { t } = useI18n();
  const { bankId = "" } = useParams();
  const key = useKeys();
  const bank = useQuery({
    queryKey: key("bank", bankId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/question-banks/{bank_id}", { params: { path: { bank_id: bankId } }, signal })),
  });
  return (
    <Page
      title={bank.data?.title ?? t("courses.questions")}
      language={bank.data?.language}
      actions={
        <Link to="/courses?view=questions" className="btn">
          {t("courses.back")}
        </Link>
      }
    >
      {bank.error && <ErrorNotice error={bank.error} onRetry={() => void bank.refetch()} />}
      {bank.isPending && <Loading />}
      {bank.data && <Editor key={bank.data.id} bank={bank.data} />}
    </Page>
  );
}
