import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { month as monthName } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Line = Schemas["UsageLine"];
type ClientUsage = Schemas["ClientUsage"];

/** This month and the eleven before it, as "2026-12". */
function lastMonths(): string[] {
  const now = new Date();
  return Array.from({ length: 12 }, (_, n) => new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - n, 1)).toISOString().slice(0, 7));
}

function save(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  link.click();
  URL.revokeObjectURL(url);
}

function LimitDialog({ of, line, onClose }: { of: ClientUsage; line: Line; onClose: () => void }) {
  const { t } = useI18n();
  const change = useChange<unknown>(onClose);
  const send = (included: number | null) =>
    change.mutate(() =>
      unwrap(
        client.PUT("/api/portfolio/limits", {
          body: { client: of.tenant_id, meter: line.meter as Schemas["LimitIn"]["meter"], included, row_version: line.row_version ?? 0 },
        }),
      ),
    );
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    send(Number(formValues(e.currentTarget).included));
  };
  return (
    <Dialog title={t("plan.title", { meter: named(t, "usage", line.meter), name: of.name })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>{t("plan.help")}</p>
        <ErrorNotice error={change.error} />
        <TextField name="included" type="number" min={0.01} step="any" inputMode="decimal" label={t("plan.included")} defaultValue={line.included ?? ""} required />
        <div className="flex flex-wrap gap-3">
          <Button type="submit" kind="primary" busy={change.isPending}>
            {t("app.save")}
          </Button>
          {line.included !== null && (
            <Button busy={change.isPending} onClick={() => send(null)}>
              {t("plan.remove")}
            </Button>
          )}
        </div>
      </form>
    </Dialog>
  );
}

function ClientPanel({ of, month }: { of: ClientUsage; month: string }) {
  const { t, language } = useI18n();
  const { can } = useMe();
  const [open, setOpen] = useState<Line | null>(null);
  const number = new Intl.NumberFormat(language, { maximumFractionDigits: 2 });
  return (
    <Panel title={of.name}>
      <Table
        caption={t("plan.caption", { name: of.name, month: monthName(`${month}-01`, language) })}
        rows={of.lines}
        rowKey={(x) => x.meter}
        columns={[
          { label: t("usage.meter"), cell: (x) => named(t, "usage", x.meter) },
          { label: t("plan.used"), cell: (x) => <bdi className="tabular-nums">{number.format(x.quantity)}</bdi> },
          { label: t("plan.included"), cell: (x) => (x.included === null ? t("plan.noLimit") : <bdi className="tabular-nums">{number.format(x.included)}</bdi>) },
          {
            label: t("plan.state"),
            cell: (x) =>
              x.extra > 0 ? (
                <Tag kind="bad">{t("plan.over", { n: number.format(x.extra) })}</Tag>
              ) : x.level >= 80 ? (
                <Tag>{t("plan.near", { n: x.level })}</Tag>
              ) : (
                x.included !== null && t("plan.fine")
              ),
          },
          ...(can("org.manage")
            ? [
                {
                  label: t("plan.action"),
                  cell: (x: Line) =>
                    x.row_version === null ? null : (
                      <Button onClick={() => setOpen(x)} aria-label={t("plan.changeOf", { meter: named(t, "usage", x.meter), name: of.name })}>
                        {t("plan.change")}
                      </Button>
                    ),
                },
              ]
            : []),
        ]}
      />
      {open && <LimitDialog of={of} line={open} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

export function Component() {
  const { t, language } = useI18n();
  const key = useKeys();
  const [months] = useState(lastMonths);
  const [month, setMonth] = useState(months[0] ?? "");
  const query = useQuery({
    queryKey: key("usage-of-clients", month),
    queryFn: ({ signal }) => unwrap(client.GET("/api/portfolio/usage", { params: { query: { month } }, signal })),
  });
  const file = useMutation({
    mutationFn: async (kind: "csv" | "json") => save(`usage-all-${month}.${kind}`, await unwrap(client.POST("/api/portfolio/statement", { body: { month, kind }, parseAs: "blob" }))),
  });
  return (
    <Page title={t("nav.usage")}>
      <Panel>
        <p className="max-w-prose">{t("plan.about")}</p>
        <SelectField label={t("plan.month")} value={month} onChange={(e) => setMonth(e.target.value)}>
          {months.map((m) => (
            <option key={m} value={m}>
              {monthName(`${m}-01`, language)}
            </option>
          ))}
        </SelectField>
        {query.data?.preliminary && <Notice>{t("plan.running")}</Notice>}
        <ErrorNotice error={file.error} />
        <div className="flex flex-wrap gap-3">
          <Button busy={file.isPending} onClick={() => file.mutate("csv")}>
            {t("plan.csv")}
          </Button>
          <Button busy={file.isPending} onClick={() => file.mutate("json")}>
            {t("plan.json")}
          </Button>
        </div>
      </Panel>
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {query.data?.clients.length === 0 && <Notice>{t("portfolio.none")}</Notice>}
      {query.data?.clients.map((c) => (
        <ClientPanel key={c.tenant_id} of={c} month={month} />
      ))}
    </Page>
  );
}
