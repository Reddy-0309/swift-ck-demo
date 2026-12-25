import { ExternalLink } from "lucide-react";
import { Panel } from "@/design/ui";
import { useI18n } from "@/lib/i18n";

/** The address was typed by the team and is outside this platform, so it gets nothing from here. */
export function AppLink({ address, version }: { address: string; version: string }) {
  const { t } = useI18n();
  return (
    <Panel title={t("build.app")}>
      <p>
        <bdi className="font-semibold">{t("app.versionN", { version })}</bdi>
      </p>
      <p className="break-all">
        <bdi dir="ltr">{address}</bdi>
      </p>
      <p>
        <a className="btn" href={address} target="_blank" rel="noopener noreferrer">
          <ExternalLink aria-hidden size={18} /> {t("app.open")}
        </a>
      </p>
      <p className="text-sm text-muted">{t("app.opens")}</p>
    </Panel>
  );
}
