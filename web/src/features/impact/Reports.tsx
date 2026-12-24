import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useMe } from "@/app/session";
import { Button, Check, ErrorNotice, Loading, Notice, Panel, SelectField, Table, Tag } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { saveFile } from "@/features/localisation/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dayIn } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { quarterName, useOverview } from "./data";

function Make() {
  const { t } = useI18n();
  const quarters = useOverview(null);
  const [chosen, setChosen] = useState("");
  const make = useChange<unknown>();
  const table = useChange<Schemas["FileOut"]>(({ filename, text }) => saveFile(filename, text, "text/csv"));
  // The last whole quarter is what people usually report on.
  const quarter = chosen || (quarters.data?.quarters[1] ?? "");
  return (
    <Panel title={t("reports.make")}>
      <p className="max-w-prose">{t("reports.help")}</p>
      {quarters.error && <ErrorNotice error={quarters.error} onRetry={() => void quarters.refetch()} />}
      {quarters.isPending && <Loading />}
      {quarters.data && (
        <>
          <div className="max-w-xs">
            <SelectField label={t("impact.quarter")} value={quarter} onChange={(e) => setChosen(e.target.value)}>
              {quarters.data.quarters.map((q) => (
                <option key={q} value={q}>
                  {quarterName(q, t)}
                </option>
              ))}
            </SelectField>
          </div>
          <ErrorNotice error={make.error ?? table.error} />
          <div className="flex flex-wrap gap-3">
            <Button kind="primary" busy={make.isPending} onClick={() => make.mutate(() => unwrap(client.POST("/api/impact/reports", { body: { quarter } })))}>
              {t("reports.pdf")}
            </Button>
            <Button busy={table.isPending} onClick={() => table.mutate(() => unwrap(client.POST("/api/impact/table", { body: { quarter } })))}>
              {t("reports.csv")}
            </Button>
          </div>
        </>
      )}
    </Panel>
  );
}

function Made() {
  const { t, language } = useI18n();
  const { org, can } = useMe();
  const key = useKeys();
  const list = useQuery({
    queryKey: key("reports"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/impact/reports", { signal })),
    refetchInterval: (q) => (q.state.data?.some((r) => r.state === "waiting") ? 2000 : false),
  });
  const download = useChange<Schemas["ReportLink"]>(({ url }) => location.assign(url));
  return (
    <Panel title={t("reports.title")}>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      <ErrorNotice error={download.error} />
      {list.data?.length === 0 && <Notice>{t("reports.none")}</Notice>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("reports.title")}
          rows={list.data}
          rowKey={(r) => r.id}
          columns={[
            { label: t("impact.quarter"), cell: (r) => <strong>{quarterName(r.quarter, t)}</strong> },
            { label: t("reports.asked"), cell: (r) => dayIn(r.created_at, org.timezone, language) },
            { label: t("reports.why"), cell: (r) => t(r.scheduled ? "reports.bySchedule" : "reports.byPerson") },
            {
              label: t("reports.file"),
              cell: (r) =>
                r.state !== "ready" ? (
                  <Tag kind={r.state === "late" ? "bad" : "plain"}>{t(`reports.${r.state}`)}</Tag>
                ) : can("report.export") ? (
                  <Button
                    aria-label={t("reports.downloadName", { quarter: quarterName(r.quarter, t) })}
                    busy={download.isPending}
                    onClick={() => download.mutate(() => unwrap(client.POST("/api/impact/reports/{report_id}/link", { params: { path: { report_id: r.id } } })))}
                  >
                    {t("reports.download")}
                  </Button>
                ) : (
                  t("reports.ready")
                ),
            },
          ]}
        />
      )}
    </Panel>
  );
}

function ReadersForm({ people }: { people: Schemas["ReportReaderOut"][] }) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState(() => new Set(people.filter((p) => p.chosen).map((p) => p.user_id)));
  const save = useChange<unknown>();
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(() => unwrap(client.PUT("/api/impact/readers", { body: { user_ids: [...chosen] } })));
      }}
    >
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <div>
        {people.map((p) => (
          <Check
            key={p.user_id}
            label={p.name}
            checked={chosen.has(p.user_id)}
            onChange={(e) => {
              const next = new Set(chosen);
              if (e.target.checked) next.add(p.user_id);
              else next.delete(p.user_id);
              setChosen(next);
              save.reset();
            }}
          />
        ))}
      </div>
      <div>
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("app.save")}
        </Button>
      </div>
    </form>
  );
}

function Readers() {
  const { t } = useI18n();
  const key = useKeys();
  const people = useQuery({ queryKey: key("report-readers"), queryFn: ({ signal }) => unwrap(client.GET("/api/impact/readers", { signal })) });
  return (
    <Panel title={t("reports.schedule")}>
      <p className="max-w-prose">{t("reports.scheduleHelp")}</p>
      {people.error && <ErrorNotice error={people.error} onRetry={() => void people.refetch()} />}
      {people.isPending && <Loading />}
      {people.data?.length === 0 && <Notice>{t("reports.nobody")}</Notice>}
      {people.data && people.data.length > 0 && <ReadersForm people={people.data} />}
    </Panel>
  );
}

export function Reports() {
  const { can } = useMe();
  return (
    <>
      {can("report.export") && <Make />}
      <Made />
      {can("report.export") && <Readers />}
    </>
  );
}
