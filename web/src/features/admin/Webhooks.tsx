import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, Table, Tag, TextField } from "@/design/ui";
import { Secret } from "@/design/Secret";
import { useChange, useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Hook = Schemas["WebhookOut"];
const EVENTS = ["course.completed", "certificate.issued", "certificate.revoked"] as const;

function HookDialog({ hook, onClose, onSecret }: { hook: Hook | null; onClose: () => void; onSecret: (secret: string) => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const done = (made?: Schemas["WebhookMade"]) => {
    onClose();
    if (made) onSecret(made.secret);
    void refresh();
  };
  const params = { path: { webhook_id: hook?.id ?? "" } };
  const save = useConfirmed(async (body: Schemas["WebhookIn"]) => {
    if (!hook) return unwrap(client.POST("/api/webhooks", { body }));
    await unwrap(client.PUT("/api/webhooks/{webhook_id}", { params, body }));
    return undefined;
  }, done);
  const renew = useConfirmed(() => unwrap(client.POST("/api/webhooks/{webhook_id}/secret", { params })), done);
  const remove = useConfirmed(async () => {
    await unwrap(client.DELETE("/api/webhooks/{webhook_id}", { params }));
    return undefined;
  }, done);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const chosen = ticked(e.currentTarget, "events");
    save.mutate({
      name: v["name"] ?? "",
      url: v["url"] ?? "",
      events: EVENTS.filter((x) => chosen.includes(x)),
      enabled: v["enabled"] === "on",
      row_version: hook?.row_version ?? 0,
    });
  };
  return (
    <Dialog title={hook ? hook.name : t("hooks.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <TextField name="name" required maxLength={120} label={t("people.name")} defaultValue={hook?.name} />
        <TextField name="url" type="url" required maxLength={500} dir="ltr" label={t("hooks.url")} hint={t("hooks.urlHint")} defaultValue={hook?.url} />
        <fieldset>
          <legend className="font-semibold">{t("hooks.events")}</legend>
          {EVENTS.map((x) => (
            <Check key={x} name="events" value={x} label={t(`hooks.${x}`)} defaultChecked={hook ? hook.events.includes(x) : true} />
          ))}
        </fieldset>
        <Check name="enabled" label={t("hooks.enabled")} defaultChecked={hook?.enabled ?? true} />
        <ErrorNotice error={save.error ?? renew.error ?? remove.error} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
          {hook && (
            <>
              <Button
                busy={renew.isPending}
                onClick={() => {
                  if (confirm(t("hooks.newSecretSure"))) renew.mutate(undefined);
                }}
              >
                {t("hooks.newSecret")}
              </Button>
              <Button
                busy={remove.isPending}
                onClick={() => {
                  if (confirm(t("hooks.removeSure", { name: hook.name }))) remove.mutate(undefined);
                }}
              >
                {t("hooks.remove")}
              </Button>
            </>
          )}
        </div>
      </form>
      {save.dialog}
      {renew.dialog}
      {remove.dialog}
    </Dialog>
  );
}

function Recent({ hook }: { hook: Hook }) {
  const { t, language } = useI18n();
  const again = useChange<unknown>();
  const result = (d: Schemas["DeliveryOut"]) => {
    if (d.delivered_at) return <Tag kind="good">{t("hooks.delivered")}</Tag>;
    const why = d.problem?.replaceAll("_", " ") ?? (d.status ? String(d.status) : "");
    return (
      <>
        <Tag kind={d.gave_up_at ? "strong" : "plain"}>{t(d.gave_up_at ? "hooks.failed" : "hooks.waiting", { n: d.attempts })}</Tag> <bdi>{why}</bdi>
      </>
    );
  };
  return (
    <>
      <ErrorNotice error={again.error} />
      <Table
        caption={t("hooks.recent")}
        rows={hook.recent}
        rowKey={(d) => d.id}
        columns={[
          { label: t("hooks.when"), cell: (d) => dateTime(d.created_at, language) },
          { label: t("hooks.event"), cell: (d) => named(t, "hooks", d.event) },
          { label: t("hooks.result"), cell: result },
          {
            label: t("orgs.actions"),
            cell: (d) =>
              d.gave_up_at && (
                <Button
                  busy={again.isPending}
                  onClick={() => again.mutate(() => unwrap(client.POST("/api/webhook-deliveries/{delivery_id}/again", { params: { path: { delivery_id: d.id } } })))}
                >
                  {t("hooks.again")}
                </Button>
              ),
          },
        ]}
      />
    </>
  );
}

export function Webhooks() {
  const { t } = useI18n();
  const key = useKeys();
  const [open, setOpen] = useState<Hook | "new" | null>(null);
  const [secret, setSecret] = useState("");
  const list = useQuery({
    queryKey: key("webhooks"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/webhooks", { signal })),
    // While a message waits, look again: a delivery takes seconds.
    refetchInterval: (q) => (q.state.data?.some((h) => h.recent.some((d) => !d.delivered_at && !d.gave_up_at)) ? 5000 : false),
  });
  const test = useChange<unknown>();
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  return (
    <Panel title={t("settings.webhooks")}>
      <p className="max-w-prose">{t("hooks.help")}</p>
      {list.data.length === 0 && <p>{t("hooks.none")}</p>}
      <ErrorNotice error={test.error} />
      <ul className="divide-y divide-line">
        {list.data.map((h) => (
          <li key={h.id} className="grid gap-3 py-4 first:pt-0">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <h3>
                  <bdi>{h.name}</bdi> <Tag kind={h.enabled ? "good" : "plain"}>{t(h.enabled ? "settings.on" : "settings.off")}</Tag>
                </h3>
                <p className="break-all text-muted">
                  <bdi>{h.url}</bdi>
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button aria-label={t("enrol.changeOf", { name: h.name })} onClick={() => setOpen(h)}>
                  {t("enrol.change")}
                </Button>
                <Button
                  aria-label={t("hooks.testOf", { name: h.name })}
                  busy={test.isPending}
                  onClick={() => test.mutate(() => unwrap(client.POST("/api/webhooks/{webhook_id}/test", { params: { path: { webhook_id: h.id } } })))}
                >
                  {t("hooks.test")}
                </Button>
              </div>
            </div>
            {h.recent.length > 0 && <Recent hook={h} />}
          </li>
        ))}
      </ul>
      <div>
        <Button kind="primary" onClick={() => setOpen("new")}>
          {t("hooks.add")}
        </Button>
      </div>
      {open && <HookDialog hook={open === "new" ? null : open} onClose={() => setOpen(null)} onSecret={setSecret} />}
      {secret && (
        <Dialog title={t("hooks.secret")} onClose={() => setSecret("")}>
          <div className="grid gap-4">
            <Notice>{t("hooks.secretOnce")}</Notice>
            <Secret label={t("hooks.secret")} value={secret} />
          </div>
        </Dialog>
      )}
    </Panel>
  );
}
