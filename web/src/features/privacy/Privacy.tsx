import { useMe } from "@/app/session";
import { Page } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import { useI18n } from "@/lib/i18n";
import { Minors } from "./Minors";
import { Requests } from "./Requests";
import { Holds, Retention } from "./Retention";

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const views = [
    ["requests", "privacy.requests"],
    ["minors", "minors.title"],
    ...(can("privacy.manage") ? [["holds", "holds.title"] as const] : []),
    ...(can("retention.manage") ? [["retention", "retention.title"] as const] : []),
  ] as const;
  const view = useView(["requests", "minors", "holds", "retention"]);
  const now = views.some(([v]) => v === view) ? view : "requests";
  return (
    <Page title={t("nav.privacy")}>
      <Views label={t("nav.privacy")} views={views} now={now} />
      {now === "requests" && <Requests />}
      {now === "minors" && <Minors />}
      {now === "holds" && <Holds />}
      {now === "retention" && <Retention />}
    </Page>
  );
}
