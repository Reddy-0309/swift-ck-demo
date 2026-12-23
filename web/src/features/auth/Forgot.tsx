import { useMutation } from "@tanstack/react-query";
import type { SubmitEvent } from "react";
import { Link } from "react-router";
import { Button, ErrorNotice, Notice, TextField } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { AuthFrame } from "./Frame";

export function Forgot() {
  const { t } = useI18n();
  const ask = useMutation({
    mutationFn: (body: { org: string; login: string }) => unwrap(client.POST("/api/auth/forgot", { body })),
  });
  return (
    <AuthFrame title={t("forgot.title")}>
      <p>{t("forgot.help")}</p>
      <ErrorNotice error={ask.error} />
      {ask.isSuccess ? (
        <Notice kind="done">{t("forgot.done")}</Notice>
      ) : (
        <form
          className="grid gap-4"
          onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            ask.mutate({ org: v.org ?? "", login: v.login ?? "" });
          }}
        >
          <TextField name="org" label={t("signin.org")} autoCapitalize="none" autoComplete="organization" dir="ltr" required />
          <TextField name="login" label={t("signin.login")} autoCapitalize="none" autoComplete="username" dir="ltr" required />
          <Button kind="primary" type="submit" busy={ask.isPending}>
            {t("forgot.submit")}
          </Button>
        </form>
      )}
      <div className="flex flex-wrap gap-x-6">
        <Link className="inline-flex min-h-11 items-center" to="/activate">
          {t("signin.firstTime")}
        </Link>
        <Link className="inline-flex min-h-11 items-center" to="/">
          {t("code.back")}
        </Link>
      </div>
    </AuthFrame>
  );
}
