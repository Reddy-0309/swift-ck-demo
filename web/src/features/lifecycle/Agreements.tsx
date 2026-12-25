import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag, TextArea, TextField } from "@/design/ui";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useAgreements } from "./data";

export const NDA_STATE = { sent: "strong", signed: "good", cancelled: "plain" } as const;

/** Two steps: the details, then the exact text that both sides will sign. */
function SendForm({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const { org } = useMe();
  const navigate = useNavigate();
  const refresh = useRefresh();
  const [party, setParty] = useState<Schemas["NdaIn"]>({ legal_name: org.name, address: "" });
  const preview = useMutation({ mutationFn: (body: Schemas["NdaIn"]) => unwrap(client.POST("/api/ndas/preview", { body })) });
  const send = useMutation({
    mutationFn: () => unwrap(client.POST("/api/ndas", { body: party })),
    onSuccess: async (made) => {
      await refresh();
      await navigate(`/agreements/${made.id}`);
    },
  });
  if (preview.data) {
    return (
      <Dialog wide title={preview.data.title} onClose={onClose}>
        <div className="grid gap-4">
          <p className="max-w-prose whitespace-pre-line">{preview.data.body}</p>
          <ErrorNotice error={send.error} />
          <p>{t("nda.sendHelp")}</p>
          <div className="flex flex-wrap gap-2">
            <Button kind="primary" busy={send.isPending} onClick={() => send.mutate()}>
              {t("nda.send")}
            </Button>
            <Button onClick={() => preview.reset()}>{t("nda.back")}</Button>
          </div>
        </div>
      </Dialog>
    );
  }
  return (
    <Dialog title={t("nda.new")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          const body = { legal_name: v["name"] ?? "", address: v["address"] ?? "" };
          setParty(body);
          preview.mutate(body);
        }}
      >
        <ErrorNotice error={preview.error} />
        <TextField name="name" label={t("nda.legalName")} defaultValue={party.legal_name} maxLength={200} required />
        <TextArea name="address" label={t("nda.address")} defaultValue={party.address} minLength={5} maxLength={500} required />
        <div>
          <Button type="submit" kind="primary" busy={preview.isPending}>
            {t("nda.preview")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const [adding, setAdding] = useState(false);
  const found = useAgreements();
  return (
    <Page
      title={t("nav.agreements")}
      actions={
        can("nda.manage") && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("nda.new")}
          </Button>
        )
      }
    >
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data?.length === 0 && <Notice>{t("nda.none")}</Notice>}
      {found.data && found.data.length > 0 && (
        <Panel>
          <Table
            caption={t("nav.agreements")}
            rows={found.data}
            rowKey={(x) => x.id}
            columns={[
              {
                label: t("nda.name"),
                cell: (x) => (
                  <>
                    <Link to={`/agreements/${x.id}`} aria-label={`${t("nda.number", { n: x.number })}: ${x.title}`}>
                      {x.title}
                    </Link>
                    <bdi className="block text-sm text-muted">{x.legal_name}</bdi>
                  </>
                ),
              },
              { label: t("nda.sent"), cell: (x) => day(x.created_at.slice(0, 10), "en") },
              { label: t("nda.state"), cell: (x) => <Tag kind={NDA_STATE[x.state]}>{t(`nda.state.${x.state}`)}</Tag> },
              {
                label: t("nda.signatures"),
                cell: (x) => (x.signatures.length === 0 ? t("nda.unsigned") : x.signatures.map((y) => t(`nda.side.${y.side}`)).join(", ")),
              },
            ]}
          />
        </Panel>
      )}
      {adding && <SendForm onClose={() => setAdding(false)} />}
    </Page>
  );
}
