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
          <p className="flex flex-wrap gap-3">
            {!away && (
              <Link to="/learn" className="btn btn-primary">
                {t("nav.learn")}
              </Link>
            )}
            <Link to="/field" className={`btn ${away ? "btn-primary" : ""}`}>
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
