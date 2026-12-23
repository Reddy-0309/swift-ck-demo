import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, TextField } from "@/design/ui";
import { Secret } from "@/design/Secret";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

/** Typed with commas or spaces between them. */
export const several = (text: string | undefined) => [...new Set((text ?? "").split(/[\s,]+/).filter(Boolean))];

function Sso({ now }: { now: Schemas["DirectoryOut"] }) {
  const { t } = useI18n();
  const { org } = useMe();
  const refresh = useRefresh();
  const save = useConfirmed((body: Schemas["SsoIn"]) => unwrap(client.PUT("/api/connections/sso", { body })), () => void refresh());
  const { sso } = now;
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const secret = v["client_secret"] ?? "";
    save.mutate({
      issuer: v["issuer"] ?? "",
      client_id: v["client_id"] ?? "",
      // Null leaves the stored secret as it is, and an empty text removes it.
      client_secret: v["forget"] === "on" ? "" : secret || null,
      domains: several(v["domains"]),
      create_accounts: v["create"] === "on",
      enabled: v["enabled"] === "on",
      row_version: sso?.row_version ?? 0,
    });
  };
  return (
    <Panel title={t("sso.title")}>
      <p className="max-w-prose">{t("sso.help")}</p>
      {now.redirect_uris.map((uri) => (
        <Secret key={uri} label={t("sso.redirects")} value={uri} />
      ))}
      <form className="grid max-w-2xl gap-4" onSubmit={submit}>
        <TextField name="issuer" type="url" required maxLength={500} dir="ltr" label={t("sso.issuer")} hint={t("sso.issuerHint")} defaultValue={sso?.issuer} />
        <TextField name="client_id" required maxLength={200} dir="ltr" autoComplete="off" label={t("sso.client")} defaultValue={sso?.client_id} />
        <TextField
          name="client_secret"
          type="password"
          maxLength={500}
          dir="ltr"
          autoComplete="off"
          label={t("sso.secret")}
          hint={t(sso?.has_secret ? "sso.secretKept" : "sso.secretHint")}
        />
        {sso?.has_secret && <Check name="forget" label={t("sso.secretRemove")} />}
        <TextField name="domains" dir="ltr" label={t("sso.domains")} hint={t("sso.domainsHint")} defaultValue={sso?.domains.join(", ")} />
        <Check name="create" label={t("sso.create")} hint={t("sso.createHint")} defaultChecked={sso?.create_accounts ?? false} />
        <Check name="enabled" label={t("sso.enabled")} hint={org.name} defaultChecked={sso?.enabled ?? false} />
        <ErrorNotice error={save.error} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
      {save.dialog}
    </Panel>
  );
}

function Scim({ now }: { now: Schemas["DirectoryOut"] }) {
  const { t, language } = useI18n();
  const refresh = useRefresh();
  const [token, setToken] = useState("");
  const make = useConfirmed(
    () => unwrap(client.POST("/api/connections/scim-token")),
    (made) => {
      setToken(made.token);
      void refresh();
    },
  );
  const stop = useConfirmed(() => unwrap(client.DELETE("/api/connections/scim-token")), () => void refresh());
  return (
    <Panel title={t("scim.title")}>
      <p className="max-w-prose">{t("scim.help")}</p>
      <Secret label={t("scim.url")} value={now.scim_url} />
      {now.scim_since && (
        <p>
          {t("scim.since", { date: dateTime(now.scim_since, language) })}.{" "}
          {now.scim_last_used ? t("scim.used", { date: dateTime(now.scim_last_used, language) }) : t("scim.unused")}.
        </p>
      )}
      <ErrorNotice error={make.error ?? stop.error} />
      <div className="flex flex-wrap gap-2">
        <Button
          busy={make.isPending}
          onClick={() => {
            if (!now.scim_since || confirm(t("scim.replaceSure"))) make.mutate(undefined);
          }}
        >
          {t(now.scim_since ? "scim.replace" : "scim.make")}
        </Button>
        {now.scim_since && (
          <Button
            busy={stop.isPending}
            onClick={() => {
              if (confirm(t("scim.stopSure"))) stop.mutate(undefined);
            }}
          >
            {t("scim.stop")}
          </Button>
        )}
      </div>
      {token && (
        <Dialog title={t("scim.key")} onClose={() => setToken("")}>
          <div className="grid gap-4">
            <Notice>{t("scim.once")}</Notice>
            <Secret label={t("scim.key")} value={token} />
          </div>
        </Dialog>
      )}
      {make.dialog}
      {stop.dialog}
    </Panel>
  );
}

export function Directory() {
  const key = useKeys();
  const now = useQuery({ queryKey: key("connections"), queryFn: ({ signal }) => unwrap(client.GET("/api/connections", { signal })) });
  if (now.error) return <ErrorNotice error={now.error} onRetry={() => void now.refetch()} />;
  if (!now.data) return <Loading />;
  return (
    <>
      <Sso key={now.data.sso?.row_version ?? 0} now={now.data} />
      <Scim now={now.data} />
    </>
  );
}
