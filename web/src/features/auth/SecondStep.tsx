import { useMutation } from "@tanstack/react-query";
import { type SubmitEvent } from "react";
import { useSession } from "@/app/session";
import { Button, ErrorNotice, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { EnglishOnly, useI18n } from "@/lib/i18n";
import { Enrol } from "./Enrol";
import { AuthFrame } from "./Frame";
import type { Portal } from "./portal";

export interface Next {
  step: "mfa" | "mfa_enrol";
  challenge: string;
}

/** What the service still asks for after a password, a provider or a launch. Null when that was all. */
export async function enter(reply: Schemas["SignInOut"], begin: (token: Schemas["TokenOut"]) => Promise<void>): Promise<Next | null> {
  if (reply.token) await begin(reply.token);
  else if (reply.challenge && reply.step !== "done") return { step: reply.step, challenge: reply.challenge };
  return null;
}

export function SecondStep({ next, portal, onBack, onDone }: { next: Next; portal?: Portal | undefined; onBack: () => void; onDone?: () => void }) {
  const { t } = useI18n();
  const { begin } = useSession();
  const done = async (token: Schemas["TokenOut"]) => {
    await begin(token);
    onDone?.();
  };
  const verify = useMutation({
    mutationFn: async (code: string) => done(await unwrap(client.POST("/api/auth/mfa/verify", { body: { challenge: next.challenge, code } }))),
  });
  if (next.step === "mfa_enrol") {
    return (
      <AuthFrame title={t("enrol.title")} portal={portal}>
        <EnglishOnly>
          <Enrol challenge={next.challenge} onDone={done} />
        </EnglishOnly>
      </AuthFrame>
    );
  }
  return (
    <AuthFrame title={t("mfa.title")} portal={portal}>
      <ErrorNotice error={verify.error} />
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          verify.mutate(formValues(e.currentTarget).code ?? "");
        }}
      >
        <TextField name="code" label={t("mfa.code")} hint={t("mfa.help")} autoComplete="one-time-code" autoCapitalize="characters" dir="ltr" required />
        <Button kind="primary" type="submit" busy={verify.isPending}>
          {t("mfa.submit")}
        </Button>
        <Button onClick={onBack}>{t("code.back")}</Button>
      </form>
    </AuthFrame>
  );
}
