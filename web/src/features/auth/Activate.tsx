import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link } from "react-router";
import { Button, Check, ErrorNotice, Notice, TextField } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { AuthFrame } from "./Frame";

export function Activate() {
  const { t } = useI18n();
  const [show, setShow] = useState(false);
  const save = useMutation({
    mutationFn: (v: Record<string, string | undefined>) =>
      unwrap(
        client.POST("/api/auth/activate", {
          body: { org: v.org ?? "", login: v.login ?? "", code: v.code ?? "", password: v.password ?? "" },
        }),
      ),
  });
  return (
    <AuthFrame title={t("code.title")}>
      <ErrorNotice error={save.error} />
      {save.isSuccess ? (
        <Notice kind="done">{t("code.done")}</Notice>
      ) : (
        <form
          className="grid gap-4"
          onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
            e.preventDefault();
            save.mutate(formValues(e.currentTarget));
          }}
        >
          <TextField name="org" label={t("signin.org")} autoCapitalize="none" autoComplete="organization" dir="ltr" required />
          <TextField name="login" label={t("signin.login")} autoCapitalize="none" autoComplete="username" dir="ltr" required />
          <TextField name="code" label={t("code.code")} autoCapitalize="characters" autoComplete="one-time-code" dir="ltr" required />
          <div>
            <TextField
              name="password"
              label={t("code.newPassword")}
              hint={t("code.rule")}
              type={show ? "text" : "password"}
              autoComplete="new-password"
              dir="ltr"
              required
            />
            <Check label={t("signin.show")} checked={show} onChange={(e) => setShow(e.target.checked)} />
          </div>
          <Button kind="primary" type="submit" busy={save.isPending}>
            {t("code.submit")}
          </Button>
        </form>
      )}
      <Link className="inline-flex min-h-11 items-center" to="/">
        {t("code.back")}
      </Link>
    </AuthFrame>
  );
}
