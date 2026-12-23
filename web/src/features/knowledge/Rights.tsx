import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link } from "react-router";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextArea, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { useChange, useKeys } from "./data";

type Rights = Schemas["RightsOut"];
const KINDS = ["licence", "voice_release", "own_work"] as const;

export function useRights() {
  const key = useKeys();
  return useQuery({ queryKey: key("rights"), queryFn: ({ signal }) => unwrap(client.GET("/api/rights", { signal })) });
}

export function useTemplates() {
  const key = useKeys();
  return useQuery({ queryKey: key("templates"), queryFn: ({ signal }) => unwrap(client.GET("/api/slide-templates", { signal })) });
}

/** The last day counts, so the record ends when that day is over here. */
const endOf = (day: string | undefined) => (day ? new Date(`${day}T23:59:59`).toISOString() : null);
const dayOf = (value: string) => {
  const d = new Date(value);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

function RightsDialog({ record, onClose }: { record?: Rights; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<Rights>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const licence = v["licence"] ?? "";
    const expires_at = endOf(v["expires"]);
    save.mutate(() =>
      record
        ? unwrap(
            client.PUT("/api/rights/{rights_id}", {
              params: { path: { rights_id: record.id } },
              body: { row_version: record.row_version, licence, expires_at },
            }),
          )
        : unwrap(client.POST("/api/rights", {
              body: { kind: KINDS.find((k) => k === v["kind"]) ?? "licence", title: v["title"] ?? "", holder: v["holder"] ?? "", licence, expires_at },
            })),
    );
  };
  return (
    <Dialog title={record ? record.title : t("rights.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        {!record && (
          <>
            <SelectField name="kind" label={t("rights.kind")} defaultValue="licence">
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`rightsKind.${k}`)}
                </option>
              ))}
            </SelectField>
            <TextField name="title" label={t("rights.what")} maxLength={200} required />
            <TextField name="holder" label={t("rights.holder")} maxLength={200} required />
          </>
        )}
        <TextArea name="licence" label={t("rights.licence")} defaultValue={record?.licence} maxLength={500} required />
        <TextField name="expires" type="date" label={t("rights.expires")} defaultValue={record?.expires_at ? dayOf(record.expires_at) : ""} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(record ? "app.save" : "rights.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function TemplateDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const add = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const file = new FormData(e.currentTarget).get("file");
    const name = formValues(e.currentTarget)["name"] ?? "";
    if (!(file instanceof File) || add.isPending) return;
    add.mutate(async () => unwrap(client.POST("/api/slide-templates", { body: { name, upload_id: await upload("template", file) } })));
  };
  return (
    <Dialog title={t("rights.addTemplate")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error} />
        <TextField name="file" type="file" accept=".pptx" label={t("rights.templateFile")} required />
        <TextField name="name" label={t("people.name")} maxLength={200} required />
        {add.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("rights.addTemplate")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const [open, setOpen] = useState<"" | "add" | "template" | Rights>("");
  const [now] = useState(() => Date.now());
  const rights = useRights();
  const templates = useTemplates();
  const close = () => setOpen("");
  return (
    <Page
      title={t("rights.title")}
      actions={
        <div className="flex flex-wrap gap-2">
          <Button kind="primary" onClick={() => setOpen("add")}>
            {t("rights.add")}
          </Button>
          <Button onClick={() => setOpen("template")}>{t("rights.addTemplate")}</Button>
        </div>
      }
    >
      <p>
        <Link to="/assets?view=uses">{t("assets.uses")}</Link>
      </p>
      <Panel title={t("rights.records")}>
        {rights.error && <ErrorNotice error={rights.error} onRetry={() => void rights.refetch()} />}
        {rights.isPending && <Loading />}
        {rights.data?.length === 0 && <Notice>{t("rights.none")}</Notice>}
        {rights.data && rights.data.length > 0 && (
          <Table
            caption={t("rights.records")}
            rows={rights.data}
            rowKey={(r) => r.id}
            columns={[
              { label: t("rights.what"), cell: (r) => r.title },
              { label: t("rights.kind"), cell: (r) => named(t, "rightsKind", r.kind) },
              { label: t("rights.holder"), cell: (r) => r.holder },
              { label: t("rights.licence"), cell: (r) => r.licence },
              {
                label: t("rights.ends"),
                cell: (r) => {
                  if (!r.expires_at) return t("rights.never");
                  const when = dateTime(r.expires_at, "en");
                  return Date.parse(r.expires_at) <= now ? <strong className="text-danger">{t("rights.ended", { when })}</strong> : when;
                },
              },
              {
                label: t("orgs.actions"),
                cell: (r) => (
                  <Button aria-label={`${t("rights.change")}: ${r.title}`} onClick={() => setOpen(r)}>
                    {t("rights.change")}
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Panel>
      <Panel title={t("rights.templates")}>
        {templates.error && <ErrorNotice error={templates.error} onRetry={() => void templates.refetch()} />}
        {templates.isPending && <Loading />}
        {templates.data?.length === 0 && <p>{t("rights.noTemplates")}</p>}
        <ul className="ms-5 list-disc">
          {templates.data?.map((x) => (
            <li key={x.id}>
              {x.name}, {dateTime(x.created_at, "en")}
            </li>
          ))}
        </ul>
      </Panel>
      {open === "add" && <RightsDialog onClose={close} />}
      {open === "template" && <TemplateDialog onClose={close} />}
      {typeof open === "object" && <RightsDialog record={open} onClose={close} />}
    </Page>
  );
}
