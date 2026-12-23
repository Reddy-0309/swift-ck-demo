import { Ban, Check, Clock } from "lucide-react";
import { useI18n } from "@/lib/i18n";

const ICON = { valid: Check, lapsed: Clock, revoked: Ban };
type State = keyof typeof ICON;

/** Icon, colour and words: the state never depends on colour alone. */
export function CertificateState({ state, large = false }: { state: State; large?: boolean }) {
  const { t } = useI18n();
  const Icon = ICON[state];
  return (
    <span className={`inline-flex items-center gap-1.5 font-semibold ${large ? "text-xl" : "text-sm"} ${state === "valid" ? "text-safe" : "text-danger"}`}>
      <Icon aria-hidden className={`shrink-0 ${large ? "size-6" : "size-4"}`} />
      {t(`cert.${state}`)}
    </span>
  );
}
