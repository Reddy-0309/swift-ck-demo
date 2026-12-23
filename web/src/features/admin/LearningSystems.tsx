import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Table, Tag, TextField } from "@/design/ui";
import { Secret } from "@/design/Secret";
import { useChange, useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime, roleName } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { several } from "./Directory";

type Platform = Schemas["PlatformOut"];
const ROLES = ["instructor", "learning_lead"] as const;

function PlatformDialog({ platform, onClose }: { platform: Platform | null; onClose: () => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const save = useConfirmed(
    async (body: Schemas["PlatformIn"]) => {
      if (platform) await unwrap(client.PUT("/api/lti/{platform_id}", { params: { path: { platform_id: platform.id } }, body }));
      else await unwrap(client.POST("/api/lti", { body }));
    },
    () => {
      onClose();
      void refresh();
    },
  );
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    save.mutate({
      name: v["name"] ?? "",
      issuer: v["issuer"] ?? "",
      client_id: v["client_id"] ?? "",
      auth_url: v["auth_url"] ?? "",
      token_url: v["token_url"] ?? "",
      keys_url: v["keys_url"] ?? "",
      deployments: several(v["deployments"]),
      staff_role: ROLES.find((r) => r === v["staff_role"]) ?? null,
      enabled: v["enabled"] === "on",
      row_version: platform?.row_version ?? 0,
    });
  };
  const address = { type: "url", dir: "ltr", required: true, maxLength: 500 } as const;
  return (
    <Dialog title={platform ? platform.name : t("lti.add")} wide onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <TextField name="name" required maxLength={120} label={t("people.name")} defaultValue={platform?.name} />
        <TextField name="issuer" {...address} label={t("lti.issuer")} defaultValue={platform?.issuer} />
        <TextField name="client_id" required maxLength={200} dir="ltr" autoComplete="off" label={t("lti.client")} defaultValue={platform?.client_id} />
        <TextField name="auth_url" {...address} label={t("lti.authUrl")} defaultValue={platform?.auth_url} />
        <TextField name="token_url" {...address} label={t("lti.tokenUrl")} defaultValue={platform?.token_url} />
        <TextField name="keys_url" {...address} label={t("lti.platformKeys")} defaultValue={platform?.keys_url} />
        <TextField name="deployments" required dir="ltr" label={t("lti.deployments")} hint={t("lti.deploymentsHint")} defaultValue={platform?.deployments.join(", ")} />
        <SelectField name="staff_role" label={t("lti.staff")} defaultValue={platform?.staff_role ?? ""}>
          <option value="">{t("lti.staffNone")}</option>
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {roleName(r)}
            </option>
          ))}
        </SelectField>
        <Check name="enabled" label={t("lti.enabled")} defaultChecked={platform?.enabled ?? true} />
        <ErrorNotice error={save.error} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
      {save.dialog}
    </Dialog>
  );
}

export function LearningSystems() {
  const { t, language } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const [open, setOpen] = useState<Platform | "new" | null>(null);
  const now = useQuery({ queryKey: key("lti"), queryFn: ({ signal }) => unwrap(client.GET("/api/lti", { signal })) });
  const fetchNames = useChange<unknown>();
  if (now.error) return <ErrorNotice error={now.error} onRetry={() => void now.refetch()} />;
  if (!now.data) return <Loading />;
  const s = now.data;
  return (
    <>
      <Panel title={t("lti.platforms")}>
        <p className="max-w-prose">{t("lti.help")}</p>
        {s.platforms.length === 0 && <p>{t("lti.none")}</p>}
        <ul className="divide-y divide-line">
          {s.platforms.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div className="min-w-0">
                <p className="font-semibold">
                  <bdi>{p.name}</bdi> <Tag kind={p.enabled ? "good" : "plain"}>{t(p.enabled ? "settings.on" : "settings.off")}</Tag>
                </p>
                <p className="break-all text-muted">
                  <bdi>{p.issuer}</bdi>
                </p>
              </div>
              <Button aria-label={t("enrol.changeOf", { name: p.name })} onClick={() => setOpen(p)}>
                {t("enrol.change")}
              </Button>
            </li>
          ))}
        </ul>
        <div>
          <Button kind="primary" onClick={() => setOpen("new")}>
            {t("lti.add")}
          </Button>
        </div>
      </Panel>
      {open && <PlatformDialog platform={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <Panel title={t("lti.addresses")}>
        <Secret label={t("lti.loginUrl")} value={s.login_url} />
        <Secret label={t("lti.launchUrl")} value={s.launch_url} />
        <Secret label={t("lti.selectUrl")} value={s.select_url} />
        <Secret label={t("lti.keysUrl")} value={s.keys_url} />
      </Panel>
      <Panel title={t("lti.classes")}>
        <p className="max-w-prose">{t("lti.classesHelp")}</p>
        <ErrorNotice error={fetchNames.error} />
        {fetchNames.isSuccess && <Notice kind="done">{t("lti.fetching")}</Notice>}
        {s.rosters.length === 0 ? (
          <p>{t("lti.noClasses")}</p>
        ) : (
          <Table
            caption={t("lti.classes")}
            rows={s.rosters}
            rowKey={(r) => r.id}
            columns={[
              { label: t("lti.class"), cell: (r) => <bdi className="font-semibold">{r.title || r.course}</bdi> },
              { label: t("verify.course"), cell: (r) => <bdi>{r.course}</bdi> },
              { label: t("lti.platforms"), cell: (r) => <bdi>{r.platform}</bdi> },
              {
                label: t("lti.people"),
                cell: (r) => (r.problem ? <span className="font-semibold text-danger">{r.problem.replaceAll("_", " ")}</span> : r.synced_at ? t("lti.peopleFound", { found: r.found, added: r.added }) : ""),
              },
              { label: t("lti.fetched"), cell: (r) => (r.synced_at ? dateTime(r.synced_at, language) : t("hosts.never")) },
              ...(can("enrolment.manage")
                ? [
                    {
                      label: t("orgs.actions"),
                      cell: (r: Schemas["RosterOut"]) => (
                        <Button
                          aria-label={t("lti.fetchOf", { name: r.title || r.course })}
                          busy={fetchNames.isPending}
                          onClick={() => fetchNames.mutate(() => unwrap(client.POST("/api/lti-classes/{roster_id}/people", { params: { path: { roster_id: r.id } } })))}
                        >
                          {t("lti.fetch")}
                        </Button>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        )}
      </Panel>
    </>
  );
}
