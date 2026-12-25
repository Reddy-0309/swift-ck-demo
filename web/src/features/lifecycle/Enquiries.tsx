import { useState, type SubmitEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import { client, HOME, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { LOSSES, SOURCES, useEnquiries, useHomeChange, type Enquiry } from "./data";
import { Wordings } from "./Wordings";

const at = (id: string) => ({ params: { path: { enquiry_id: id } }, ...HOME });
const STATE = { open: "plain", proposed: "strong", client: "good", lost: "plain" } as const;

function EnquiryForm({ row, onClose }: { row?: Enquiry; onClose: () => void }) {
  const { t } = useI18n();
  const save = useHomeChange(
    (body: Schemas["EnquiryIn"]) =>
      row
        ? unwrap(client.PUT("/api/enquiries/{enquiry_id}", { body: { ...body, row_version: row.row_version }, ...at(row.id) }))
        : unwrap(client.POST("/api/enquiries", { body, ...HOME })),
    onClose,
  );
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    save.mutate({
      company: v["company"] ?? "",
      contact_name: v["contact"] ?? "",
      contact_email: v["email"] || null,
      contact_phone: v["phone"] ?? "",
      need: v["need"] ?? "",
      source: SOURCES.find((s) => s === v["source"]) ?? "other",
    });
  };
  return (
    <Dialog title={t(row ? "enquiry.edit" : "enquiry.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="company" label={t("enquiry.company")} defaultValue={row?.company} maxLength={200} required />
        <TextField name="contact" label={t("enquiry.contactName")} defaultValue={row?.contact_name} maxLength={120} required />
        <TextField name="email" type="email" label={t("enquiry.email")} defaultValue={row?.contact_email ?? ""} maxLength={254} dir="ltr" />
        <TextField name="phone" type="tel" label={t("enquiry.phone")} defaultValue={row?.contact_phone} maxLength={40} dir="ltr" />
        <TextArea name="need" label={t("enquiry.need")} defaultValue={row?.need} rows={3} minLength={2} maxLength={5000} required />
        <SelectField name="source" label={t("enquiry.source")} defaultValue={row?.source ?? "website"}>
          {SOURCES.map((s) => (
            <option key={s} value={s}>
              {t(`enquiry.source.${s}`)}
            </option>
          ))}
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("enquiry.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Propose({ row, onClose }: { row: Enquiry; onClose: () => void }) {
  const { t } = useI18n();
  const send = useHomeChange(
    (code: string) => unwrap(client.POST("/api/enquiries/{enquiry_id}/propose", { body: { code, row_version: row.row_version }, ...at(row.id) })),
    onClose,
  );
  return (
    <Dialog title={t("enquiry.propose")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          send.mutate(formValues(e.currentTarget)["code"] ?? "");
        }}
      >
        <p>{t("enquiry.proposeHelp")}</p>
        <ErrorNotice error={send.error} />
        <TextField
          name="code"
          label={t("enquiry.code")}
          hint={t("enquiry.codeHint")}
          defaultValue={row.client_id ?? ""}
          pattern="[a-z0-9][a-z0-9\-]{1,62}"
          autoCapitalize="none"
          required
        />
        <div>
          <Button type="submit" kind="primary" busy={send.isPending}>
            {t("enquiry.propose")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Decide({ row, onClose }: { row: Enquiry; onClose: () => void }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const decide = useHomeChange(
    (agree: boolean) => unwrap(client.POST("/api/enquiries/{enquiry_id}/decide", { body: { agree, note, row_version: row.row_version }, ...at(row.id) })),
    onClose,
  );
  return (
    <Dialog title={t("enquiry.decideTitle", { name: row.company })} onClose={onClose}>
      <div className="grid gap-4">
        <p>{t("enquiry.decideHelp", { code: row.client_id ?? "" })}</p>
        <ErrorNotice error={decide.error} />
        <TextArea label={t("enquiry.returnWhy")} hint={t("enquiry.returnHint")} value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
        <div className="flex flex-wrap gap-2">
          <Button kind="primary" busy={decide.isPending} onClick={() => decide.mutate(true)}>
            {t("enquiry.approve")}
          </Button>
          <Button busy={decide.isPending} onClick={() => decide.mutate(false)}>
            {t("enquiry.return")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function Lose({ row, onClose }: { row: Enquiry; onClose: () => void }) {
  const { t } = useI18n();
  const lose = useHomeChange(
    (reason: Schemas["EnquiryLost"]["reason"]) =>
      unwrap(client.POST("/api/enquiries/{enquiry_id}/lose", { body: { reason, row_version: row.row_version }, ...at(row.id) })),
    onClose,
  );
  return (
    <Dialog title={t("enquiry.lose")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const reason = formValues(e.currentTarget)["reason"];
          lose.mutate(LOSSES.find((x) => x === reason) ?? "other");
        }}
      >
        <p>{t("enquiry.loseHelp")}</p>
        <ErrorNotice error={lose.error} />
        <SelectField name="reason" label={t("enquiry.loseWhy")}>
          {LOSSES.map((x) => (
            <option key={x} value={x}>
              {t(`enquiry.lost.${x}`)}
            </option>
          ))}
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={lose.isPending}>
            {t("enquiry.lose")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

type Doing = { what: "edit" | "propose" | "decide" | "lose"; row: Enquiry };
const DIALOGS = { edit: EnquiryForm, propose: Propose, decide: Decide, lose: Lose };

function Listing({ title, empty, list }: { title: string; empty: string; list: Enquiry[] }) {
  const { t } = useI18n();
  const { can } = useMe();
  const [doing, setDoing] = useState<Doing | null>(null);
  const Open = doing && DIALOGS[doing.what];
  const button = (what: Doing["what"], row: Enquiry) => (
    <Button aria-label={`${t(`enquiry.${what}`)}: ${row.company}`} kind={what === "decide" ? "primary" : "plain"} onClick={() => setDoing({ what, row })}>
      {t(`enquiry.${what}`)}
    </Button>
  );
  if (list.length === 0) return <Notice>{empty}</Notice>;
  return (
    <Panel title={title}>
      <Table
        caption={title}
        rows={list}
        rowKey={(x) => x.id}
        columns={[
          {
            label: t("enquiry.company"),
            cell: (x) => (
              <>
                <bdi className="font-semibold">{x.company}</bdi>
                <span className="block text-sm text-muted">{t(`enquiry.source.${x.source}`)}</span>
                {x.owner && <span className="block text-sm text-muted">{t("enquiry.owner", { name: x.owner })}</span>}
              </>
            ),
          },
          {
            label: t("enquiry.contact"),
            cell: (x) => (
              <>
                <bdi>{x.contact_name}</bdi>
                {x.contact_email && (
                  <a className="block break-all" href={`mailto:${x.contact_email}`}>
                    <bdi>{x.contact_email}</bdi>
                  </a>
                )}
                {x.contact_phone && <bdi className="block">{x.contact_phone}</bdi>}
              </>
            ),
          },
          { label: t("enquiry.need"), cell: (x) => <span className="whitespace-pre-line">{x.need}</span> },
          {
            label: t("enquiry.state"),
            cell: (x) => (
              <>
                <Tag kind={STATE[x.state]}>{t(`enquiry.state.${x.state}`)}</Tag>
                {x.client_id && <bdi className="block text-sm">{x.client_id}</bdi>}
                {x.lost_reason && <span className="block text-sm">{t(`enquiry.lost.${x.lost_reason}`)}</span>}
                {x.note && <span className="block text-sm">{t("enquiry.returned", { why: x.note })}</span>}
              </>
            ),
          },
          {
            label: t("enquiry.actions"),
            cell: (x) => (
              <div className="flex flex-wrap gap-2">
                {x.state === "open" && can("enquiry.manage") && (
                  <>
                    {button("propose", x)}
                    {button("edit", x)}
                    {button("lose", x)}
                  </>
                )}
                {x.may_decide && button("decide", x)}
              </div>
            ),
          },
        ]}
      />
      {doing && Open && <Open row={doing.row} onClose={() => setDoing(null)} />}
    </Panel>
  );
}

const VIEWS = ["open", "closed", "wording"] as const;

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const view = useView(VIEWS);
  const [adding, setAdding] = useState(false);
  const found = useEnquiries();
  const closed = (x: Enquiry) => x.state === "client" || x.state === "lost";
  return (
    <Page
      title={t("nav.enquiries")}
      actions={
        view === "open" &&
        can("enquiry.manage") && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("enquiry.new")}
          </Button>
        )
      }
    >
      <Views label={t("enquiry.views")} now={view} views={[["open", "enquiry.open"], ["closed", "enquiry.closed"], ["wording", "enquiry.wording"]]} />
      {view === "wording" && <Wordings />}
      {view !== "wording" && found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {view !== "wording" && found.isPending && <Loading />}
      {found.data && view === "open" && <Listing title={t("enquiry.open")} empty={t("enquiry.noneOpen")} list={found.data.filter((x) => !closed(x))} />}
      {found.data && view === "closed" && <Listing title={t("enquiry.closed")} empty={t("enquiry.noneClosed")} list={found.data.filter(closed)} />}
      {adding && <EnquiryForm onClose={() => setAdding(false)} />}
    </Page>
  );
}
