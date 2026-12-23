import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link } from "react-router";
import { useSession } from "@/app/session";
import { Button, Check, ErrorNotice, Notice, TextField } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { formValues } from "@/lib/forms";
import { AuthFrame } from "./Frame";
import { usePortalHere, usePortalOf } from "./portal";
import { enter, SecondStep, type Next } from "./SecondStep";

export function SignIn({ ended }: { ended: boolean }) {
  const { t } = useI18n();
  const { begin } = useSession();
  const [show, setShow] = useState(false);
  const [next, setNext] = useState<Next | null>(null);
  const here = usePortalHere();
  const [typed, setTyped] = useState("");
  // At a client's own address nobody has to know a code.
  const org = here?.org ?? typed.trim().toLowerCase();
  const found = usePortalOf(here?.org ? "" : typed);
  const portal = here?.portal?.known ? here.portal : found;

  const signIn = useMutation({
    mutationFn: async (body: { org: string; login: string; password: string }) => setNext(await enter(await unwrap(client.POST("/api/auth/login", { body })), begin)),
  });
  const away = useMutation({
    mutationFn: async () => location.assign((await unwrap(client.POST("/api/sso/start", { body: { org } }))).url),
  });

  if (next) return <SecondStep next={next} portal={portal} onBack={() => setNext(null)} />;
  return (
    <AuthFrame title={t("signin.title")} portal={portal}>
      {ended && <Notice>{t("signin.ended")}</Notice>}
      <ErrorNotice error={signIn.error ?? away.error} />
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          signIn.mutate({ org: here?.org ?? v.org ?? "", login: v.login ?? "", password: v.password ?? "" });
        }}
      >
        {!here?.org && (
          <TextField
            name="org"
            label={t("signin.org")}
            hint={t("signin.orgHint")}
            autoComplete="organization"
            autoCapitalize="none"
            spellCheck={false}
            dir="ltr"
            required
            onChange={(e) => setTyped(e.target.value)}
          />
        )}
        <TextField
          name="login"
          label={t("signin.login")}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          dir="ltr"
          required
        />
        <div>
          <TextField
            name="password"
            label={t("signin.password")}
            type={show ? "text" : "password"}
            autoComplete="current-password"
            dir="ltr"
            required
          />
          <Check label={t("signin.show")} checked={show} onChange={(e) => setShow(e.target.checked)} />
        </div>
        <Button kind="primary" type="submit" busy={signIn.isPending}>
          {t("signin.submit")}
        </Button>
        {/* Below the form, so nothing moves under a finger when it appears. */}
        {portal?.sso && (
          <Button busy={away.isPending} onClick={() => away.mutate()}>
            {t("signin.sso")}
          </Button>
        )}
      </form>
      <ul className="grid gap-1">
        <li>
          <Link className="inline-flex min-h-11 items-center" to="/activate">
            {t("signin.firstTime")}
          </Link>
        </li>
        <li>
          <Link className="inline-flex min-h-11 items-center" to="/forgot">
            {t("signin.forgot")}
          </Link>
        </li>
      </ul>
    </AuthFrame>
  );
}
