import { useMutation } from "@tanstack/react-query";
import { useEffect, useState, type SubmitEvent } from "react";
import { QrCode } from "@/design/QrCode";
import { Button, Check, ErrorNotice, Loading, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Token = Schemas["TokenOut"];

export function Enrol({ challenge, onDone }: { challenge: string; onDone: (token: Token) => Promise<void> }) {
  const { t } = useI18n();
  const [saved, setSaved] = useState(false);
  const begin = useMutation({
    mutationFn: () => unwrap(client.POST("/api/auth/mfa/enrol/begin", { body: { challenge } })),
  });
  const confirm = useMutation({
    mutationFn: (code: string) => unwrap(client.POST("/api/auth/mfa/enrol/confirm", { body: { challenge, code } })),
  });
  const { mutate: start } = begin;
  useEffect(() => start(), [start]);

  if (confirm.data) {
    const token = confirm.data;
    return (
      <div className="grid gap-4">
        <h2>{t("enrol.codes")}</h2>
        <p>{t("enrol.codesHelp")}</p>
        <ul className="grid grid-cols-1 gap-1 rounded-md border border-line bg-surface p-3 tabular-nums sm:grid-cols-2">
          {(token.recovery_codes ?? []).map((c) => (
            <li key={c}>
              <bdi>{c}</bdi>
            </li>
          ))}
        </ul>
        <Check label={t("enrol.saved")} checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        <Button kind="primary" disabled={!saved} onClick={() => void onDone(token)}>
          {t("mfa.submit")}
        </Button>
      </div>
    );
  }
  if (begin.error) return <ErrorNotice error={begin.error} />;
  if (!begin.data) return <Loading />;
  return (
    <div className="grid gap-4">
      <p>{t("enrol.why")}</p>
      <div>
        <p className="mb-2 font-semibold">{t("enrol.scan")}</p>
        <QrCode text={begin.data.otpauth_url} label={t("enrol.scan")} />
      </div>
      <p>
        {t("enrol.key")}: <bdi className="font-semibold break-all">{begin.data.secret}</bdi>
      </p>
      <ErrorNotice error={confirm.error} />
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          confirm.mutate(formValues(e.currentTarget).code ?? "");
        }}
      >
        <TextField name="code" label={t("enrol.code")} inputMode="numeric" autoComplete="one-time-code" dir="ltr" required />
        <Button kind="primary" type="submit" busy={confirm.isPending}>
          {t("enrol.submit")}
        </Button>
      </form>
    </div>
  );
}
