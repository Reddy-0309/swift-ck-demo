import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag, TextField } from "@/design/ui";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { StateTag } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Host = Schemas["HostListed"];
type Secrets = Schemas["HostSecrets"];

const roles = (text: string | undefined) => [...new Set((text ?? "").split(",").map((r) => r.trim()).filter(Boolean))];

function Secret({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="font-semibold">{label}</p>
      <p className="rounded-md border border-line bg-paper p-3 break-all">
        <bdi>{value}</bdi>
      </p>
    </div>
  );
}

function SecretsDialog({ made, onClose }: { made: Secrets; onClose: () => void }) {
  const { t } = useI18n();
  return (
    <Dialog title={t("hosts.secretsTitle", { name: made.host.name })} onClose={onClose}>
      <div className="grid gap-4">
        <Notice>{t("hosts.secretsHelp")}</Notice>
        <Secret label={t("hosts.id")} value={made.host.id} />
        <Secret label={t("hosts.key")} value={made.api_key} />
        <Secret label={t("hosts.claimSecret")} value={made.claim_secret} />
      </div>
    </Dialog>
  );
}

function HostDialog({ host, onClose, onSecrets }: { host?: Host; onClose: () => void; onSecrets: (made: Secrets) => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const done = (made?: Secrets) => {
    if (made) onSecrets(made);
    else onClose();
    return refresh();
  };
  const save = useConfirmed(
    async (v: { name: string; work_roles: string[]; active: boolean }) => {
      if (!host) return unwrap(client.POST("/api/hosts", { body: { name: v.name, work_roles: v.work_roles } }));
      await unwrap(client.PUT("/api/hosts/{host_id}", { params: { path: { host_id: host.id } }, body: { ...v, row_version: host.row_version } }));
      return undefined;
    },
    (made) => void done(made),
  );
  const rotate = useConfirmed(
    (id: string) => unwrap(client.POST("/api/hosts/{host_id}/key", { params: { path: { host_id: id } } })),
    (made) => void done(made),
  );
  const [sure, setSure] = useState(false);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    save.mutate({ name: v["name"] ?? "", work_roles: roles(v["roles"]), active: !host || ticked(e.currentTarget, "active").length > 0 });
  };
  return (
    <Dialog title={host ? host.name : t("hosts.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error ?? rotate.error} />
        <TextField name="name" label={t("people.name")} defaultValue={host?.name} maxLength={120} required />
        <TextField name="roles" label={t("hosts.roles")} hint={t("hosts.rolesHint")} defaultValue={host?.work_roles.join(", ")} />
        {host && <Check name="active" label={t("hosts.active")} hint={t("hosts.activeHint")} defaultChecked={host.status === "active"} />}
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(host ? "app.save" : "hosts.add")}
          </Button>
        </div>
      </form>
      {host && (
        <div className="mt-5 grid gap-3 border-t border-line pt-4">
          <Check label={t("hosts.rotateSure")} checked={sure} onChange={(e) => setSure(e.target.checked)} />
          <div>
            <Button kind="danger" disabled={!sure} busy={rotate.isPending} onClick={() => rotate.mutate(host.id)}>
              {t("hosts.rotate")}
            </Button>
          </div>
        </div>
      )}
      {save.dialog}
      {rotate.dialog}
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const [open, setOpen] = useState<"" | "add" | Host>("");
  const [secrets, setSecrets] = useState<Secrets | null>(null);
  const list = useQuery({ queryKey: key("hosts"), queryFn: ({ signal }) => unwrap(client.GET("/api/hosts", { signal })) });
  const close = () => setOpen("");
  const show = (made: Secrets) => {
    close();
    setSecrets(made);
  };
  return (
    <Page
      title={t("hosts.title")}
      actions={
        <Button kind="primary" onClick={() => setOpen("add")}>
          {t("hosts.add")}
        </Button>
      }
    >
      <Panel>
        <p>{t("hosts.help")}</p>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <Notice>{t("hosts.none")}</Notice>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("hosts.title")}
            rows={list.data}
            rowKey={(h) => h.id}
            columns={[
              { label: t("people.name"), cell: (h) => h.name },
              { label: t("people.status"), cell: (h) => <Tag kind={h.status === "active" ? "good" : "bad"}>{t(`hosts.${h.status}`)}</Tag> },
              { label: t("hosts.roles"), cell: (h) => h.work_roles.join(", ") || t("studio.none") },
              { label: t("hosts.lastUsed"), cell: (h) => (h.last_used_at ? dateTime(h.last_used_at, "en") : t("hosts.never")) },
              {
                label: t("hosts.packages"),
                cell: (h) =>
                  h.deployments.length === 0 ? (
                    t("studio.none")
                  ) : (
                    <ul className="grid gap-1">
                      {h.deployments.map((d) => (
                        <li key={d.package_id}>
                          {d.package_name} <StateTag group="packages" state={d.content} />
                        </li>
                      ))}
                    </ul>
                  ),
              },
              {
                label: t("orgs.actions"),
                cell: (h) => (
                  <Button aria-label={`${t("hosts.change")}: ${h.name}`} onClick={() => setOpen(h)}>
                    {t("hosts.change")}
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Panel>
      {open === "add" && <HostDialog onClose={close} onSecrets={show} />}
      {typeof open === "object" && <HostDialog host={open} onClose={close} onSecrets={show} />}
      {secrets && <SecretsDialog made={secrets} onClose={() => setSecrets(null)} />}
    </Page>
  );
}
