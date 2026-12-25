import { Tag } from "@/design/ui";
import type { Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export type Contract = Schemas["ContractOut"];
export type Ticket = Schemas["TicketListed"];

export const KINDS = ["danger", "fault", "question", "change"] as const;

const STATE = { new: "strong", open: "strong", waiting: "plain", solved: "good", moved: "plain" } as const;

export function TicketState({ of }: { of: Ticket["state"] }) {
  const { t } = useI18n();
  return <Tag kind={STATE[of]}>{t(`ticket.state.${of}`)}</Tag>;
}

export function Kind({ of }: { of: Ticket["kind"] }) {
  const { t } = useI18n();
  return <Tag kind={of === "danger" ? "bad" : "plain"}>{t(`ticket.short.${of}`)}</Tag>;
}

export function Plan({ of }: { of: Ticket["cover"] }) {
  const { t } = useI18n();
  return <>{t(`ticket.cover.${of ?? "none"}`)}</>;
}
