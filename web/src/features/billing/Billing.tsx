import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode, type SubmitEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextArea, TextField } from "@/design/ui";
import { client, HOME, unwrap, type Schemas } from "@/lib/api";
import { day, money, month as monthName } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { lastMonths, save as saveFile } from "@/lib/save";
import { Facts, useBankRows } from "./Paper";

type Version = Schemas["SettingsOut"];
type Values = Schemas["SettingsIn"];
const KEY = ["billing-settings"];

function useSaved() {
  const queries = useQueryClient();
  return () => queries.invalidateQueries({ queryKey: KEY });
}

/** A new version starts from what is in use, because most changes are small. */
function Form({ from, version, onClose }: { from: Values | undefined; version: number; onClose: () => void }) {
  const { t } = useI18n();
  const saved = useSaved();
  const save = useMutation({
    mutationFn: (body: Schemas["SettingsChange"]) => unwrap(client.PUT("/api/billing/settings", { body, ...HOME })),
    onSuccess: async () => {
      await saved();
      onClose();
    },
  });
  const field = (name: string, label: string, value?: string, more: object = {}) => (
    <TextField name={name} label={label} defaultValue={value} maxLength={200} autoComplete="off" required {...more} />
  );
  const rate = (value?: number) => (value === undefined ? undefined : String(value / 100));
  const number = { type: "number", min: "0", max: "100", step: "0.01" };
  const code = { dir: "ltr", pattern: "99[0-9]{4}", maxLength: 6 };
  const work = t("billing.work");
  const amc = t("billing.amc");
  return (
    <Dialog wide title={t("billing.settings")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const of = (name: string) => v[name]?.trim() ?? "";
          const share = (name: string) => Math.round(Number(v[name]) * 100);
          save.mutate({
            legal_name: of("name"), address: of("address"), gstin: of("gstin"), prefix: of("prefix"),
            work_sac: of("work_sac"), work_rate: share("work_rate"), amc_sac: of("amc_sac"), amc_rate: share("amc_rate"),
            bank: { holder: of("holder"), name: of("bank"), account: of("account"), ifsc: of("ifsc") },
            signatory: of("signatory"), row_version: version,
          });
        }}
      >
        {field("name", t("profile.name"), from?.legal_name)}
        <TextArea name="address" label={t("profile.address")} defaultValue={from?.address} minLength={5} maxLength={500} required />
        <div className="grid gap-4 sm:grid-cols-2">
          {field("gstin", t("profile.gstin"), from?.gstin, { dir: "ltr", maxLength: 15 })}
          {field("prefix", t("billing.prefix"), from?.prefix, { hint: t("billing.prefixHint"), dir: "ltr", pattern: "[A-Z]{1,3}", maxLength: 3 })}
          {field("work_sac", t("billing.sacOf", { what: work }), from?.work_sac, code)}
          {field("work_rate", t("billing.rateOf", { what: work }), rate(from?.work_rate), number)}
          {field("amc_sac", t("billing.sacOf", { what: amc }), from?.amc_sac, code)}
          {field("amc_rate", t("billing.rateOf", { what: amc }), rate(from?.amc_rate), number)}
          {field("holder", t("paper.holder"), from?.bank.holder)}
          {field("bank", t("paper.bankName"), from?.bank.name)}
          {field("account", t("paper.account"), from?.bank.account, { dir: "ltr", inputMode: "numeric", pattern: "[0-9]{6,20}", maxLength: 20 })}
          {field("ifsc", t("paper.ifsc"), from?.bank.ifsc, { dir: "ltr", maxLength: 11 })}
          {field("signatory", t("billing.signatory"), from?.signatory)}
        </div>
        <ErrorNotice error={save.error} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("profile.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Shown({ title, of, children }: { title: string; of: Version; children?: ReactNode }) {
  const { t } = useI18n();
  const bank = useBankRows();
  const { data } = of;
  const somebody = t("billing.somebody");
  const tax = (sac: string, rate: number) => t("billing.sacShown", { sac, rate: rate / 100 });
  return (
    <Panel title={title}>
      <p>
        {t("billing.by", { name: of.author ?? somebody })}
        {of.approved_at && `. ${t("billing.approvedBy", { name: of.approved_by ?? somebody, when: day(of.approved_at, "en") })}`}
      </p>
      <Facts
        rows={[
          [t("profile.name"), data.legal_name],
          [t("profile.address"), data.address],
          [t("profile.gstin"), <bdi key="g">{data.gstin}</bdi>],
          [t("billing.prefix"), <bdi key="p">{data.prefix}</bdi>],
          [t("billing.work"), tax(data.work_sac, data.work_rate)],
          [t("billing.amc"), tax(data.amc_sac, data.amc_rate)],
          ...bank(data.bank),
          [t("billing.signatory"), data.signatory],
        ]}
      />
      {children}
    </Panel>
  );
}

function Approve({ row }: { row: Version }) {
  const { t } = useI18n();
  const saved = useSaved();
  const approve = useConfirmed(
    (row_version: number) => unwrap(client.POST("/api/billing/settings/approve", { body: { row_version }, ...HOME })),
    () => void saved(),
  );
  return (
    <div className="grid gap-3">
      <p>{t("billing.approveHelp")}</p>
      <ErrorNotice error={approve.error} />
      <div>
        <Button kind="primary" busy={approve.isPending} onClick={() => approve.mutate(row.row_version)}>
          {t("billing.approve")}
        </Button>
      </div>
      {approve.dialog}
    </div>
  );
}

function Settings() {
  const { t } = useI18n();
  const { can } = useMe();
  const [open, setOpen] = useState(false);
  const found = useQuery({ queryKey: KEY, queryFn: ({ signal }) => unwrap(client.GET("/api/billing/settings", { signal, ...HOME })) });
  const { current, waiting } = found.data ?? {};
  return (
    <>
      <Panel title={t("billing.settings")}>
        <p className="max-w-prose">{t("billing.settingsHelp")}</p>
        {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
        {found.isPending && <Loading />}
        {current === null && <Notice>{t("billing.none")}</Notice>}
        {found.data && can("invoice.manage") && (
          <div>
            <Button onClick={() => setOpen(true)}>{t(waiting ? "billing.edit" : "billing.write")}</Button>
          </div>
        )}
      </Panel>
      {waiting && (
        <Shown title={t("billing.waiting", { n: waiting.number })} of={waiting}>
          {waiting.may_approve && <Approve row={waiting} />}
        </Shown>
      )}
      {current && <Shown title={t("billing.current", { n: current.number })} of={current} />}
      {open && <Form from={(waiting ?? current)?.data} version={waiting?.row_version ?? 0} onClose={() => setOpen(false)} />}
    </>
  );
}

const BANDS = ["not_due", "to_30", "to_60", "to_90", "over_90", "total"] as const;

function Ageing() {
  const { t } = useI18n();
  const found = useQuery({ queryKey: ["billing-ageing"], queryFn: ({ signal }) => unwrap(client.GET("/api/billing/ageing", { signal, ...HOME })) });
  const rows = found.data && [...found.data.clients, { ...found.data.sum, client: "", name: t("ageing.sum") }];
  return (
    <Panel title={t("ageing.title")}>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data && <p>{t("ageing.help", { when: day(found.data.on, "en") })}</p>}
      {found.data?.clients.length === 0 && <p>{t("ageing.none")}</p>}
      {rows && rows.length > 1 && (
        <Table
          caption={t("ageing.title")}
          rows={rows}
          rowKey={(x) => x.client}
          columns={[
            { label: t("ageing.client"), cell: (x) => x.name },
            ...BANDS.map((b) => ({ label: t(`ageing.${b}`), cell: (x: Schemas["Ageing"]) => <bdi className="tabular-nums">{money(x[b])}</bdi> })),
          ]}
        />
      )}
    </Panel>
  );
}

function Register() {
  const { t } = useI18n();
  const [months] = useState(() => lastMonths(24));
  const file = useMutation({
    mutationFn: async (month: string) => saveFile(`invoices-${month}.csv`, await unwrap(client.POST("/api/billing/register", { body: { month }, parseAs: "blob", ...HOME }))),
  });
  return (
    <Panel title={t("register.title")}>
      <p className="max-w-prose">{t("register.help")}</p>
      <form
        className="grid max-w-prose gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          file.mutate(formValues(e.currentTarget)["month"] ?? "");
        }}
      >
        <SelectField name="month" label={t("register.month")}>
          {months.map((m) => (
            <option key={m} value={m}>
              {monthName(`${m}-01`, "en")}
            </option>
          ))}
        </SelectField>
        <ErrorNotice error={file.error} />
        <div>
          <Button type="submit" busy={file.isPending}>
            {t("register.download")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  return (
    <Page title={t("nav.billing")}>
      {can("invoice.manage") && <Ageing />}
      {can("invoice.manage") && <Register />}
      <Settings />
    </Page>
  );
}
