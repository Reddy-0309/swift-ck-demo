import { useMe } from "@/app/session";
import { Page, Panel } from "@/design/ui";
import { useI18n } from "@/lib/i18n";

export function Home() {
  const { t } = useI18n();
  const { me } = useMe();
  return (
    <Page title={t("home.welcome", { name: me.display_name })}>
      <Panel>
        <p>{t("home.empty")}</p>
      </Panel>
    </Page>
  );
}
