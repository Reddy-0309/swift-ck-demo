import { Copy } from "lucide-react";
import { useState } from "react";
import { useI18n } from "@/lib/i18n";
import { Button } from "./ui";

/** Something to copy into another system: a key that is shown once, or an address. */
export function Secret({ label, value }: { label: string; value: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  return (
    <div>
      <p className="font-semibold">{label}</p>
      <div className="flex flex-wrap items-stretch gap-2">
        <p className="min-w-40 grow basis-0 rounded-md border border-line bg-paper p-2.5 break-all">
          <bdi>{value}</bdi>
        </p>
        <Button aria-label={t("copy.of", { label })} onClick={() => void navigator.clipboard.writeText(value).then(() => setCopied(true))}>
          <Copy aria-hidden className="size-5" />
          <span role="status">{t(copied ? "copy.done" : "copy.copy")}</span>
        </Button>
      </div>
    </div>
  );
}
