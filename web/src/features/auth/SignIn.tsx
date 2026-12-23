import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link } from "react-router";
import { useSession } from "@/app/session";
import { Button, Check, ErrorNotice, Notice, TextField } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { EnglishOnly, useI18n } from "@/lib/i18n";
import { formValues } from "@/lib/forms";
import { Enrol } from "./Enrol";
import { AuthFrame } from "./Frame";

export function SignIn({ ended }: { ended: boolean }) {
  const { t } = useI18n();
  const { begin } = useSession();
  const [show, setShow] = useState(false);
  const [next, setNext] = useState<{ step: "mfa" | "mfa_enrol"; challenge: string } | null>(null);

  const signIn = useMutation({
    mutationFn: async (body: { org: string; login: string; password: string }) => {
      const reply = await unwrap(client.POST("/api/auth/login", { body }));
      if (reply.token) await begin(reply.token);
      else if (reply.challenge && reply.step !== "done") setNext({ step: reply.step, challenge: reply.challenge });
    },
  });
  const verify = useMutation({
    mutationFn: async (code: string) => {
      const body = { challenge: next?.challenge ?? "", code };
      await begin(await unwrap(client.POST("/api/auth/mfa/verify", { body })));
    },
  });

  if (next?.step === "mfa_enrol") {
    return (
      <AuthFrame title={t("enrol.title")}>
        <EnglishOnly>
          <Enrol challenge={next.challenge} onDone={begin} />
        </EnglishOnly>
      </AuthFrame>
    );
  }
  if (next) {
    return (
      <AuthFrame title={t("mfa.title")}>
        <ErrorNotice error={verify.error} />
        <form
          className="grid gap-4"
          onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
            e.preventDefault();
            verify.mutate(formValues(e.currentTarget).code ?? "");
          }}
        >
          <TextField
            key="mfa"
            name="code"
            label={t("mfa.code")}
            hint={t("mfa.help")}
            autoComplete="one-time-code"
            autoCapitalize="characters"
            dir="ltr"
            required
          />
          <Button kind="primary" type="submit" busy={verify.isPending}>
            {t("mfa.submit")}
          </Button>
          <Button onClick={() => setNext(null)}>{t("code.back")}</Button>
        </form>
      </AuthFrame>
    );
  }
  return (
    <AuthFrame title={t("signin.title")}>
      {ended && <Notice>{t("signin.ended")}</Notice>}
      <ErrorNotice error={signIn.error} />
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          signIn.mutate({ org: v.org ?? "", login: v.login ?? "", password: v.password ?? "" });
        }}
      >
        <TextField
          name="org"
          label={t("signin.org")}
          hint={t("signin.orgHint")}
          autoComplete="organization"
          autoCapitalize="none"
          spellCheck={false}
          dir="ltr"
          required
        />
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
