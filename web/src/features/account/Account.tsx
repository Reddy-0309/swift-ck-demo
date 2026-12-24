import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe, useSession } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, TextField } from "@/design/ui";
import { Enrol } from "@/features/auth/Enrol";
import { MyComplaints } from "@/features/grievance/MyComplaints";
import { YourData } from "./YourData";
import { client, HOME, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { dateTime, deviceName } from "@/lib/format";
import { EnglishOnly, isLanguage, LANGUAGES, useI18n } from "@/lib/i18n";

function LanguageChoice() {
  const { t, language, setLanguage } = useI18n();
  const save = useMutation({
    mutationFn: (value: string) => unwrap(client.PATCH("/api/me", { body: { language: value }, ...HOME })),
    onSuccess: (_, value) => {
      if (isLanguage(value)) setLanguage(value);
    },
  });
  return (
    <Panel title={t("account.language")}>
      <ErrorNotice error={save.error} />
      <SelectField label={t("language.choose")} value={language} disabled={save.isPending} onChange={(e) => save.mutate(e.target.value)}>
        {Object.entries(LANGUAGES).map(([code, name]) => (
          <option key={code} value={code} lang={code}>
            {name}
          </option>
        ))}
      </SelectField>
    </Panel>
  );
}

function Password() {
  const { t } = useI18n();
  const queries = useQueryClient();
  const save = useMutation({
    mutationFn: (v: { body: { current: string; new: string }; form: HTMLFormElement }) =>
      unwrap(client.POST("/api/me/password", { body: v.body, ...HOME })),
    onSuccess: (_, { form }) => {
      form.reset();
      void queries.invalidateQueries({ queryKey: ["devices"] });
    },
  });
  return (
    <Panel title={t("account.password")}>
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("account.changed")}</Notice>}
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          save.mutate({ body: { current: v.current ?? "", new: v.new ?? "" }, form: e.currentTarget });
        }}
      >
        <TextField name="current" type="password" autoComplete="current-password" label={t("account.current")} dir="ltr" required />
        <TextField name="new" type="password" autoComplete="new-password" label={t("code.newPassword")} hint={t("code.rule")} dir="ltr" required />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("account.change")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

/** Shown when the organisation has its own sign-in, or when a link from that time is still there. */
function OrganisationSignIn() {
  const { t, language } = useI18n();
  const { me } = useMe();
  const queries = useQueryClient();
  const portal = useQuery({ queryKey: ["portal", me.org.id], queryFn: () => unwrap(client.GET("/api/portal", HOME)) });
  const list = useQuery({ queryKey: ["identities"], queryFn: () => unwrap(client.GET("/api/me/sso", HOME)) });
  const link = useConfirmed(async () => location.assign((await unwrap(client.POST("/api/me/sso", { body: { purpose: "link" }, ...HOME }))).url));
  const end = useConfirmed(
    (id: string) => unwrap(client.DELETE("/api/me/sso/{identity_id}", { params: { path: { identity_id: id } }, ...HOME })),
    () => void queries.invalidateQueries({ queryKey: ["identities"] }),
  );
  const links = list.data ?? [];
  if (!portal.data?.sso && links.length === 0) return null;
  return (
    <Panel title={t("sso.title")}>
      <p>{t("account.ssoHelp")}</p>
      <ErrorNotice error={list.error ?? link.error ?? end.error} />
      <ul className="divide-y divide-line">
        {links.map((x) => (
          <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
            <div className="min-w-0">
              <p className="font-semibold break-all">
                <bdi>{x.issuer}</bdi>
              </p>
              <p className="text-sm text-muted">{t("account.ssoSince", { date: dateTime(x.created_at, language) })}</p>
            </div>
            <Button busy={end.isPending} onClick={() => end.mutate(x.id)}>
              {t("account.ssoEnd")}
            </Button>
          </li>
        ))}
      </ul>
      {portal.data?.sso && links.length === 0 && (
        <div>
          <Button busy={link.isPending} onClick={() => link.mutate(undefined)}>
            {t("account.ssoLink")}
          </Button>
        </div>
      )}
      {link.dialog}
      {end.dialog}
    </Panel>
  );
}

function Authenticator() {
  const { t } = useI18n();
  const { me } = useMe();
  const { begin } = useSession();
  const [challenge, setChallenge] = useState("");
  const toggle = useConfirmed(async () => {
    if (!me.mfa_enrolled) {
      setChallenge((await unwrap(client.POST("/api/me/mfa", HOME))).challenge);
      return;
    }
    await unwrap(client.DELETE("/api/me/mfa", HOME));
    location.reload();
  });
  return (
    <Panel title={t("account.mfa")}>
      <p>{t(me.mfa_enrolled ? "account.mfaOn" : "account.mfaOff")}</p>
      <ErrorNotice error={toggle.error} />
      {me.mfa_enrolled && me.mfa_required ? (
        <p className="text-muted">{t("account.mfaNeeded")}</p>
      ) : (
        <div>
          <Button busy={toggle.isPending} onClick={() => toggle.mutate(undefined)}>
            {t(me.mfa_enrolled ? "account.mfaTurnOff" : "account.mfaTurnOn")}
          </Button>
        </div>
      )}
      {toggle.dialog}
      {challenge && (
        <Dialog title={t("enrol.title")} onClose={() => setChallenge("")}>
          <Enrol
            challenge={challenge}
            onDone={async (token) => {
              await begin(token);
              setChallenge("");
            }}
          />
        </Dialog>
      )}
    </Panel>
  );
}

function Devices() {
  const { t, language } = useI18n();
  const queries = useQueryClient();
  const list = useQuery({ queryKey: ["devices"], queryFn: () => unwrap(client.GET("/api/me/sessions", HOME)) });
  const end = useMutation({
    mutationFn: (id: string) =>
      unwrap(client.DELETE("/api/me/sessions/{session_id}", { params: { path: { session_id: id } }, ...HOME })),
    onSuccess: () => queries.invalidateQueries({ queryKey: ["devices"] }),
  });
  return (
    <Panel title={t("account.devices")}>
      <ErrorNotice error={list.error ?? end.error} onRetry={() => void list.refetch()} />
      {list.isPending && <Loading />}
      <ul className="divide-y divide-line">
        {list.data?.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
            <div>
              <p className="font-semibold">
                <bdi>{deviceName(d.user_agent)}</bdi>
              </p>
              <p className="text-sm text-muted">
                {d.current ? t("account.thisDevice") : t("account.lastSeen", { when: dateTime(d.last_seen_at, language) })}
              </p>
            </div>
            {!d.current && (
              <Button busy={end.isPending && end.variables === d.id} onClick={() => end.mutate(d.id)}>
                {t("account.end")}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function Account() {
  const { t } = useI18n();
  const { me } = useMe();
  return (
    <Page title={t("nav.account")}>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <LanguageChoice />
        {me.has_password && <Password />}
        <OrganisationSignIn />
        <EnglishOnly>
          <Authenticator />
        </EnglishOnly>
        <Devices />
        <YourData />
        <MyComplaints />
      </div>
    </Page>
  );
}
