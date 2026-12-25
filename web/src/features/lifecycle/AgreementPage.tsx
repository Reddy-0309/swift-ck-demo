import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useParams } from "react-router";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, Check, ErrorNotice, Loading, Page, Panel, Tag, TextField } from "@/design/ui";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { NDA_STATE } from "./Agreements";
import { useAgreement, type Agreement } from "./data";

function Sign({ nda }: { nda: Agreement }) {
  const { t } = useI18n();
  const { me } = useMe();
  const refresh = useRefresh();
  const sign = useConfirmed(
    (body: Schemas["NdaSign"]) => unwrap(client.POST("/api/ndas/{nda_id}/sign", { params: { path: { nda_id: nda.id } }, body })),
    () => void refresh(),
  );
  if (!me.mfa_enrolled) {
    return (
      <Panel title={t("nda.sign")}>
        <p>{t("nda.needsApp")}</p>
        <p>
          <Link to="/account">{t("account.mfaDueLink")}</Link>
        </p>
      </Panel>
    );
  }
  return (
    <Panel title={t("nda.sign")}>
      <form
        className="grid max-w-prose gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          sign.mutate({ sha256: nda.sha256, job_title: formValues(e.currentTarget)["job"] ?? "", agree: true });
        }}
      >
        <p>{t("nda.signAs", { name: me.display_name })}</p>
        <TextField name="job" label={t("nda.job")} maxLength={120} autoComplete="organization-title" required />
        <Check label={t("nda.agree")} required />
        <ErrorNotice error={sign.error} />
        <div>
          <Button type="submit" kind="primary" busy={sign.isPending}>
            {t("nda.sign")}
          </Button>
        </div>
      </form>
      {sign.dialog}
    </Panel>
  );
}

function Cancel({ id }: { id: string }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const [sure, setSure] = useState(false);
  const cancel = useMutation({
    mutationFn: () => unwrap(client.POST("/api/ndas/{nda_id}/cancel", { params: { path: { nda_id: id } } })),
    onSuccess: refresh,
  });
  if (!sure) {
    return (
      <div className="no-print">
        <Button onClick={() => setSure(true)}>{t("nda.cancel")}</Button>
      </div>
    );
  }
  return (
    <Panel title={t("nda.cancel")}>
      <p>{t("nda.cancelSure")}</p>
      <ErrorNotice error={cancel.error} />
      <div className="flex flex-wrap gap-2">
        <Button kind="danger" busy={cancel.isPending} onClick={() => cancel.mutate()}>
          {t("nda.cancel")}
        </Button>
        <Button onClick={() => setSure(false)}>{t("app.close")}</Button>
      </div>
    </Panel>
  );
}

function Signatures({ nda }: { nda: Agreement }) {
  const { t } = useI18n();
  return (
    <Panel title={t("nda.signatures")}>
      <dl className="grid gap-3">
        {(["client", "swift"] as const).map((side) => {
          const by = nda.signatures.find((x) => x.side === side);
          return (
            <div key={side}>
              <dt className="font-semibold">{t(`nda.side.${side}`)}</dt>
              <dd>{by ? t("nda.signedBy", { name: by.name, job: by.job_title, when: dateTime(by.at, "en") }) : t("nda.unsigned")}</dd>
            </div>
          );
        })}
        <div>
          <dt className="font-semibold">{t("nda.fingerprint")}</dt>
          <dd>
            <bdi className="break-all font-mono text-sm">{nda.sha256}</bdi>
            <span className="block text-sm text-muted">{t("nda.fingerprintHelp")}</span>
          </dd>
        </div>
      </dl>
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { ndaId = "" } = useParams();
  const found = useAgreement(ndaId);
  const nda = found.data;
  return (
    <Page title={nda ? t("nda.number", { n: nda.number }) : t("nav.agreements")} actions={nda && <Button onClick={() => print()}>{t("nda.print")}</Button>}>
      <p className="no-print">
        <Link to="/agreements">{t("nda.all")}</Link>
      </p>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {nda && (
        <>
          <p>
            <Tag kind={NDA_STATE[nda.state]}>{t(`nda.state.${nda.state}`)}</Tag>
          </p>
          <Panel title={nda.title}>
            <p className="max-w-prose whitespace-pre-line">{nda.body}</p>
          </Panel>
          <Signatures nda={nda} />
          <div className="no-print grid gap-5">
            {nda.may_sign && <Sign key={nda.sha256} nda={nda} />}
            {nda.state === "sent" && can("nda.manage") && <Cancel id={nda.id} />}
          </div>
        </>
      )}
    </Page>
  );
}
