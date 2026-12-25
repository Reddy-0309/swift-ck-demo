import { useState, type SubmitEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Panel, Tag, TextArea, TextField } from "@/design/ui";
import { client, HOME, unwrap, type Schemas } from "@/lib/api";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useHomeChange, useWordings, type Wording } from "./data";

const at = (id: string) => ({ params: { path: { template_id: id } }, ...HOME });

/** A new version starts from the newest text, because most changes are small. */
function WordingForm({ row, from, onClose }: { row?: Wording; from?: Wording; onClose: () => void }) {
  const { t } = useI18n();
  const save = useHomeChange(
    (body: Schemas["NdaTemplateIn"]) =>
      row
        ? unwrap(client.PUT("/api/nda-templates/{template_id}", { body: { ...body, row_version: row.row_version }, ...at(row.id) }))
        : unwrap(client.POST("/api/nda-templates", { body, ...HOME })),
    onClose,
  );
  const start = row ?? from;
  return (
    <Dialog wide title={row ? t("wording.version", { n: row.number }) : t("wording.new")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          save.mutate({ title: v["title"] ?? "", body: v["body"] ?? "" });
        }}
      >
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("wording.title")} defaultValue={start?.title} maxLength={200} required />
        <TextArea name="body" label={t("wording.body")} hint={t("wording.bodyHint")} defaultValue={start?.body} rows={14} minLength={50} maxLength={60000} required />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("enquiry.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function One({ row, onEdit }: { row: Wording; onEdit: () => void }) {
  const { t } = useI18n();
  const { can } = useMe();
  const approve = useHomeChange(
    () => unwrap(client.POST("/api/nda-templates/{template_id}/approve", { body: { row_version: row.row_version }, ...at(row.id) })),
    () => undefined,
  );
  const somebody = t("wording.somebody");
  return (
    <Panel title={`${t("wording.version", { n: row.number })}: ${row.title}`}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Tag kind={row.current ? "good" : row.approved_at ? "plain" : "strong"}>{t(row.current ? "wording.current" : row.approved_at ? "wording.old" : "wording.draft")}</Tag>
        <span>{t("wording.by", { name: row.author ?? somebody })}</span>
        {row.approved_at && <span>{t("wording.approvedBy", { name: row.approved_by ?? somebody, when: day(row.approved_at.slice(0, 10), "en") })}</span>}
      </div>
      <details>
        <summary className="flex min-h-11 cursor-pointer items-center font-semibold">{t("wording.read")}</summary>
        <p className="max-w-prose whitespace-pre-line">{row.body}</p>
      </details>
      <ErrorNotice error={approve.error} />
      {!row.approved_at && (row.may_approve || can("nda.manage")) && (
        <div className="flex flex-wrap gap-2">
          {row.may_approve && (
            <Button kind="primary" busy={approve.isPending} onClick={() => approve.mutate(undefined)}>
              {t("wording.approve")}
            </Button>
          )}
          {can("nda.manage") && <Button onClick={onEdit}>{t("enquiry.edit")}</Button>}
        </div>
      )}
    </Panel>
  );
}

export function Wordings() {
  const { t } = useI18n();
  const { can } = useMe();
  const found = useWordings();
  const [editing, setEditing] = useState<Wording | "new" | null>(null);
  const newest = found.data?.[0];
  return (
    <>
      <p>{t("wording.help")}</p>
      {can("nda.manage") && found.data && (
        <div>
          <Button kind="primary" onClick={() => setEditing("new")}>
            {t("wording.new")}
          </Button>
        </div>
      )}
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data?.length === 0 && <Notice>{t("wording.none")}</Notice>}
      {found.data?.map((x) => <One key={x.id} row={x} onEdit={() => setEditing(x)} />)}
      {editing === "new" && <WordingForm {...(newest && { from: newest })} onClose={() => setEditing(null)} />}
      {editing && editing !== "new" && <WordingForm row={editing} onClose={() => setEditing(null)} />}
    </>
  );
}
