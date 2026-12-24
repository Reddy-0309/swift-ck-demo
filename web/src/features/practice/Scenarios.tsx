import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Table, Tag, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { In, LanguageName, LanguageSelect, StateTag } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useScenarios } from "./data";

function New({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const save = useChange<Schemas["Made"]>((made) => void navigate(`/scenarios/${made.id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { code: v["code"] ?? "", title: v["title"] ?? "", language: v["language"] ?? "en" };
    if (!save.isPending) save.mutate(() => unwrap(client.POST("/api/scenarios", { body })));
  };
  return (
    <Dialog title={t("scenarios.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("courses.name")} required maxLength={200} />
        <TextField name="code" label={t("courses.code")} hint={t("scenarios.codeHint")} required maxLength={64} />
        <LanguageSelect name="language" label={t("courses.language")} defaultValue="en" />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("scenarios.create")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const list = useScenarios();
  const [open, setOpen] = useState(false);
  return (
    <Page
      title={t("nav.scenarios")}
      actions={
        can("scenario.manage") && (
          <Button kind="primary" onClick={() => setOpen(true)}>
            {t("scenarios.new")}
          </Button>
        )
      }
    >
      <p className="max-w-prose">{t("scenarios.help")}</p>
      {open && <New onClose={() => setOpen(false)} />}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("scenarios.none")}</Notice>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("nav.scenarios")}
          rows={list.data}
          rowKey={(x) => x.id}
          columns={[
            {
              label: t("courses.name"),
              cell: (x) => (
                <Link to={`/scenarios/${x.id}`} className="inline-flex min-h-11 items-center font-semibold">
                  <In language={x.language}>{x.title}</In>
                </Link>
              ),
            },
            { label: t("courses.language"), cell: (x) => <LanguageName code={x.language} /> },
            {
              label: t("projects.status"),
              cell: (x) => (
                <span className="flex flex-wrap gap-2">
                  <StateTag state={x.state} />
                  {x.paused && <Tag kind="bad">{t("scenarios.paused")}</Tag>}
                </span>
              ),
            },
            { label: t("scenarios.attempts"), cell: (x) => x.attempts },
          ]}
        />
      )}
    </Page>
  );
}
