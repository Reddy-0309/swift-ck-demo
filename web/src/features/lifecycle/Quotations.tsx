import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Page, Panel, Table, Tag } from "@/design/ui";
import { useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day, money } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useQuotations } from "./data";
import { QuotationForm } from "./QuotationForm";

const KIND = { draft: "plain", sent: "strong", accepted: "good", declined: "bad", withdrawn: "plain" } as const;
export const ORDER_KIND = { placed: "strong", verified: "good", returned: "bad" } as const;

export function State({ quote }: { quote: Schemas["QuotationListed"] }) {
  const { t } = useI18n();
  if (quote.expired) return <Tag kind="bad">{t("quote.expired")}</Tag>;
  return <Tag kind={KIND[quote.state]}>{t(`quote.state.${quote.state}`)}</Tag>;
}

function NewQuotation({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const refresh = useRefresh();
  const save = useMutation({
    mutationFn: (body: Schemas["QuotationIn"]) => unwrap(client.POST("/api/quotations", { body })),
    onSuccess: async (made) => {
      await refresh();
      await navigate(`/quotations/${made.id}`);
    },
  });
  return <QuotationForm busy={save.isPending} error={save.error} onSave={(body) => save.mutate(body)} onClose={onClose} />;
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const [adding, setAdding] = useState(false);
  const found = useQuotations();
  return (
    <Page
      title={t("nav.quotations")}
      actions={
        can("quote.manage") && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("quote.new")}
          </Button>
        )
      }
    >
      <p>{t("quote.help")}</p>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data?.length === 0 && <Notice>{t("quote.none")}</Notice>}
      {found.data && found.data.length > 0 && (
        <Panel>
          <Table
            caption={t("nav.quotations")}
            rows={found.data}
            rowKey={(x) => x.id}
            columns={[
              {
                label: t("quote.name"),
                cell: (x) => (
                  <>
                    <Link to={`/quotations/${x.id}`}>{x.title}</Link>
                    <bdi className="block text-sm text-muted">{x.code ?? t("quote.draft")}</bdi>
                  </>
                ),
              },
              { label: t("quote.total"), cell: (x) => <bdi>{money(x.total)}</bdi> },
              { label: t("quote.validUntil"), cell: (x) => day(x.valid_until, "en") },
              { label: t("quote.state"), cell: (x) => <State quote={x} /> },
              {
                label: t("quote.order"),
                cell: (x) => (x.order_state ? <Tag kind={ORDER_KIND[x.order_state]}>{t(`order.state.${x.order_state}`)}</Tag> : t("quote.noOrder")),
              },
            ]}
          />
        </Panel>
      )}
      {adding && <NewQuotation onClose={() => setAdding(false)} />}
    </Page>
  );
}
