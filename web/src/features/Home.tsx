import { Link } from "react-router";
import { useMe } from "@/app/session";
import { Page, Panel } from "@/design/ui";
import { useI18n } from "@/lib/i18n";

export function Home() {
  const { t } = useI18n();
  const { me, away } = useMe();
  return (
    <Page title={t("home.welcome", { name: me.display_name })}>
      <Panel>
        {away || !me.is_swift ? (
          <p>
            <Link to="/field" className="btn btn-primary">
              {t("field.title")}
            </Link>
          </p>
        ) : (
          <p>{t("home.empty")}</p>
        )}
      </Panel>
    </Page>
  );
}
