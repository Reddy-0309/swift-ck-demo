import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useMe, useSession } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, TextField } from "@/design/ui";
import { Enrol } from "@/features/auth/Enrol";
import { ApiError, client, HOME, unwrap } from "@/lib/api";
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

const needsConfirming = (e: unknown) => e instanceof ApiError && e.code === "reauthentication_required";

function Authenticator() {
  const { t } = useI18n();
  const { me } = useMe();
  const { begin } = useSession();
  const [challenge, setChallenge] = useState("");
  const [confirming, setConfirming] = useState(false);
  const toggle = useMutation({
    mutationFn: async () => {
      if (!me.mfa_enrolled) {
        setChallenge((await unwrap(client.POST("/api/me/mfa", HOME))).challenge);
        return;
      }
      await unwrap(client.DELETE("/api/me/mfa", HOME));
      location.reload();
    },
    onError: (e) => {
      if (needsConfirming(e)) setConfirming(true);
    },
  });
  const confirm = useMutation({
    mutationFn: (body: { password: string; code: string }) => unwrap(client.POST("/api/me/reauth", { body, ...HOME })),
    onSuccess: () => {
      setConfirming(false);
      toggle.mutate();
    },
  });
  return (
    <Panel title={t("account.mfa")}>
      <p>{t(me.mfa_enrolled ? "account.mfaOn" : "account.mfaOff")}</p>
      {needsConfirming(toggle.error) ? null : <ErrorNotice error={toggle.error} />}
      {me.mfa_enrolled && me.mfa_required ? (
        <p className="text-muted">{t("account.mfaNeeded")}</p>
      ) : (
        <div>
          <Button busy={toggle.isPending} onClick={() => toggle.mutate()}>
            {t(me.mfa_enrolled ? "account.mfaTurnOff" : "account.mfaTurnOn")}
          </Button>
        </div>
      )}
      {confirming && (
        <Dialog title={t("account.confirm")} onClose={() => setConfirming(false)}>
          <form
            className="grid gap-4"
            onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
              e.preventDefault();
              const v = formValues(e.currentTarget);
              confirm.mutate({ password: v.password ?? "", code: v.code ?? "" });
            }}
          >
            <ErrorNotice error={confirm.error} />
            <TextField name="password" type="password" autoComplete="current-password" label={t("signin.password")} dir="ltr" required />
            {me.mfa_enrolled && <TextField name="code" label={t("mfa.code")} autoComplete="one-time-code" dir="ltr" required />}
            <Button type="submit" kind="primary" busy={confirm.isPending}>
              {t("mfa.submit")}
            </Button>
          </form>
        </Dialog>
      )}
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
  return (
    <Page title={t("nav.account")}>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <LanguageChoice />
        <Password />
        <EnglishOnly>
          <Authenticator />
        </EnglishOnly>
        <Devices />
      </div>
    </Page>
  );
}
