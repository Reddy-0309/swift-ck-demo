import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, TextField } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { useChange, useSources } from "./data";
import { LanguageName, LanguageSelect, StateTag } from "./parts";

const DOCUMENT = ".pdf,.docx,.pptx,.txt,.md";
const PICTURE = ".png,.jpg,.jpeg,.webp";

function AddDocument({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const go = useNavigate();
  const { org } = useMe();
  const add = useChange<{ id: string }>(({ id }) => void go(`/documents/${id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const values = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    if (!(file instanceof File) || add.isPending) return;
    const picture = PICTURE.split(",").some((x) => file.name.toLowerCase().endsWith(x));
    add.mutate(async () => {
      const upload_id = await upload(picture ? "image" : "document", file);
      return unwrap(
        client.POST("/api/sources", {
          body: {
            upload_id,
            title: values["title"] ?? "",
            language: values["language"] ?? "",
            document_key: values["document_key"] ?? "",
          },
        }),
      );
    });
  };
  return (
    <Dialog title={t("docs.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error} />
        <TextField name="file" type="file" label={t("studio.file")} hint={t("docs.fileHint")} accept={`${DOCUMENT},${PICTURE}`} required />
        <TextField name="title" label={t("docs.name")} maxLength={300} required />
        <TextField name="document_key" label={t("docs.number")} hint={t("docs.numberHint")} maxLength={64} />
        <LanguageSelect name="language" label={t("docs.language")} defaultValue={org.default_language} />
        {add.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("docs.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const [adding, setAdding] = useState(false);
  const list = useSources();
  return (
    <Page
      title={t("docs.title")}
      actions={
        can("source.upload") && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("docs.add")}
          </Button>
        )
      }
    >
      <Panel>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("docs.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("docs.title")}
            rows={list.data}
            rowKey={(s) => s.id}
            columns={[
              {
                label: t("docs.name"),
                cell: (s) => (
                  <Link to={`/documents/${s.id}`} lang={s.language}>
                    {s.title}
                  </Link>
                ),
              },
              { label: t("docs.number"), cell: (s) => <bdi>{s.document_key}</bdi> },
              { label: t("docs.revision"), cell: (s) => (s.superseded_by ? `${s.revision}, ${named(t, "state", "superseded").toLowerCase()}` : s.revision) },
              { label: t("people.language"), cell: (s) => <LanguageName code={s.language} /> },
              { label: t("docs.status"), cell: (s) => <StateTag group="source.status" state={s.status} /> },
              {
                label: t("docs.pages"),
                cell: (s) => (s.scanned_pages ? t("docs.pagesScanned", { pages: s.pages, scanned: s.scanned_pages }) : s.pages || ""),
              },
              { label: t("studio.updated"), cell: (s) => dateTime(s.created_at, "en") },
            ]}
          />
        )}
      </Panel>
      {adding && <AddDocument onClose={() => setAdding(false)} />}
    </Page>
  );
}
