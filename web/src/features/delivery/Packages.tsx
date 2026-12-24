import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { LanguageName, StateTag } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Package = Schemas["PackageOut"];

function PackageDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const key = useKeys();
  const options = useQuery({
    queryKey: key("package-options"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/packages/options", { signal })),
  });
  const save = useChange<Package>(onClose);
  const [problem, setProblem] = useState(false);
  const languages = [...new Set(options.data?.flatMap((o) => o.languages))];
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const [guide_ids, chosen] = [ticked(e.currentTarget, "guide"), ticked(e.currentTarget, "language")];
    const missing = guide_ids.length === 0 || chosen.length === 0;
    setProblem(missing);
    if (missing || save.isPending) return;
    const body = { name: v["name"] ?? "", guide_ids, languages: chosen, days: Number(v["days"]) };
    save.mutate(() => unwrap(client.POST("/api/packages", { body })));
  };
  return (
    <Dialog title={t("packages.add")} onClose={onClose}>
      <ErrorNotice error={options.error} onRetry={() => void options.refetch()} />
      {options.isPending && <Loading />}
      {options.data?.length === 0 && <Notice>{t("packages.noGuides")}</Notice>}
      {options.data && options.data.length > 0 && (
        <form className="grid gap-4" onSubmit={submit}>
          <ErrorNotice error={save.error} />
          {problem && <Notice kind="error">{t("packages.chooseSome")}</Notice>}
          <TextField name="name" label={t("people.name")} maxLength={120} required />
          <fieldset>
            <legend className="font-semibold">{t("packages.guides")}</legend>
            <p className="text-sm text-muted">{t("packages.guidesHint")}</p>
            {options.data.map((o) => (
              <Check key={o.guide_id} name="guide" value={o.guide_id} label={o.title} />
            ))}
          </fieldset>
          <fieldset>
            <legend className="font-semibold">{t("packages.languages")}</legend>
            {languages.map((code) => (
              <Check key={code} name="language" value={code} defaultChecked label={<LanguageName code={code} />} />
            ))}
          </fieldset>
          <TextField name="days" type="number" min={1} max={90} defaultValue={30} label={t("packages.days")} hint={t("packages.daysHint")} required />
          <div>
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("packages.add")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function Status({ row }: { row: Package }) {
  const { t } = useI18n();
  return (
    <span className="flex flex-wrap gap-1">
      {(row.usable || row.status === "withdrawn_content") && <StateTag group="packages" state={row.status} />}
      {row.expired && <Tag kind="bad">{t("packages.expired")}</Tag>}
      {row.key_revoked && <Tag kind="bad">{t("packages.keyRevoked")}</Tag>}
    </span>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const [adding, setAdding] = useState(false);
  const list = useQuery({ queryKey: key("packages"), queryFn: ({ signal }) => unwrap(client.GET("/api/packages", { signal })) });
  const download = useChange<Schemas["PackageLink"]>(({ url }) => location.assign(url));
  return (
    <Page
      title={t("packages.title")}
      actions={
        can("package.export") && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("packages.add")}
          </Button>
        )
      }
    >
      <Panel>
        <p>{t("packages.help")}</p>
        <ErrorNotice error={download.error} />
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("packages.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("packages.title")}
            rows={list.data}
            rowKey={(p) => p.package_id}
            columns={[
              { label: t("people.name"), cell: (p) => p.name },
              { label: t("people.status"), cell: (p) => <Status row={p} /> },
              { label: t("packages.guides"), cell: (p) => p.guides },
              {
                label: t("packages.languages"),
                cell: (p) =>
                  p.languages.map((code, i) => (
                    <span key={code}>
                      {i > 0 && ", "}
                      <LanguageName code={code} />
                    </span>
                  )),
              },
              { label: t("packages.expires"), cell: (p) => dateTime(p.expires_at, "en") },
              {
                label: t("orgs.actions"),
                cell: (p) =>
                  p.usable ? (
                    <Button aria-label={`${t("media.download")}: ${p.name}`} onClick={() => download.mutate(() => unwrap(client.POST("/api/packages/{package_id}/download", { params: { path: { package_id: p.package_id } } })))}>
                      {t("media.download")}
                    </Button>
                  ) : (
                    t("packages.stop")
                  ),
              },
            ]}
          />
        )}
      </Panel>
      {adding && <PackageDialog onClose={() => setAdding(false)} />}
    </Page>
  );
}
