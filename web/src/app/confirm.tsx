import { useMutation } from "@tanstack/react-query";
import { useState, type ReactNode, type SyntheticEvent } from "react";
import { Button, Dialog, ErrorNotice, TextField } from "@/design/ui";
import { ApiError, client, HOME, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useMe } from "./session";

const needsConfirming = (e: unknown) => e instanceof ApiError && e.code === "reauthentication_required";

/**
 * For changes that the service only accepts shortly after a sign-in. When it refuses, the person
 * types their password and the same change is sent again. Render ``dialog`` outside other forms.
 */
export function useConfirmed<T, V>(change: (values: V) => Promise<T>, onSuccess?: (result: T) => void) {
  const { t } = useI18n();
  const { me } = useMe();
  const [waiting, setWaiting] = useState<{ values: V } | null>(null);
  const send = useMutation<T, unknown, V>({
    mutationFn: change,
    onSuccess: (result) => onSuccess?.(result),
    onError: (e, values) => {
      if (needsConfirming(e)) setWaiting({ values });
    },
  });
  const confirm = useMutation({
    mutationFn: (body: { password: string; code: string }) => unwrap(client.POST("/api/me/reauth", { body, ...HOME })),
    onSuccess: () => {
      if (waiting) send.mutate(waiting.values);
      setWaiting(null);
    },
  });
  // Somebody without a password here shows it where they do sign in.
  const away = useMutation({
    mutationFn: async () => location.assign((await unwrap(client.POST("/api/me/sso", { body: { purpose: "confirm" }, ...HOME }))).url),
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    confirm.mutate({ password: v["password"] ?? "", code: v["code"] ?? "" });
  };
  const dialog: ReactNode = waiting && (
    <Dialog title={t("account.confirm")} onClose={() => setWaiting(null)}>
      {!me.has_password && (
        <div className="grid gap-4">
          <p>{t("account.confirmAway")}</p>
          <ErrorNotice error={away.error} />
          <div>
            <Button kind="primary" busy={away.isPending} onClick={() => away.mutate()}>
              {t("signin.sso")}
            </Button>
          </div>
        </div>
      )}
      {me.has_password && <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={confirm.error} />
        <TextField name="password" type="password" autoComplete="current-password" label={t("signin.password")} dir="ltr" required />
        {me.mfa_enrolled && <TextField name="code" label={t("mfa.code")} autoComplete="one-time-code" dir="ltr" required />}
        <Button type="submit" kind="primary" busy={confirm.isPending}>
          {t("mfa.submit")}
        </Button>
      </form>}
    </Dialog>
  );
  return { mutate: send.mutate, isPending: send.isPending, error: needsConfirming(send.error) ? null : send.error, dialog };
}
