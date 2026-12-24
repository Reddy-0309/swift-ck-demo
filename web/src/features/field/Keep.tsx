import { useMutation, useQuery } from "@tanstack/react-query";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Notice, Panel } from "@/design/ui";
import { client, HOME, unwrap } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { LANGUAGES, isLanguage, useI18n } from "@/lib/i18n";
import { keep, keepIn, removeCopy, supported, sync, useCopy } from "./copy";
import { isAway } from "./Offline";

/** The worker decides whether this phone keeps a copy, and sees what is on it. */
export function KeepOnPhone({ language }: { language: string }) {
  const { t, language: mine } = useI18n();
  const { me } = useMe();
  const { copy, syncing, error } = useCopy();
  // The service remembers a copy that the browser has deleted since.
  const known = useQuery({
    queryKey: ["field-copy", me.id],
    enabled: copy === null && supported(),
    queryFn: ({ signal }) => unwrap(client.GET("/api/field/copy", { ...HOME, signal })),
  });
  const act = useMutation({ mutationFn: (run: () => Promise<void>) => run() });
  const name = (code: string) => (isLanguage(code) ? LANGUAGES[code] : code);
  if (!supported()) return null;
  if (!copy) {
    return (
      <Panel title={t("keep.title")}>
        {known.data?.synced_at && <Notice kind="error">{t("keep.gone")}</Notice>}
        <p>{t("keep.help")}</p>
        <div>
          <Button busy={act.isPending} onClick={() => act.mutate(() => keep(me, language))}>
            {t("keep.start")}
          </Button>
        </div>
        <ErrorNotice error={act.error} />
      </Panel>
    );
  }
  const partly = [...copy.guides, ...copy.lessons].some((x) => !x.record);
  return (
    <Panel title={t("keep.title")}>
      <p>
        {t("keep.count", { guides: copy.guides.filter((g) => g.record).length, lessons: copy.lessons.filter((x) => x.record).length })}{" "}
        <span lang={copy.language}>{name(copy.language)}</span>
        {copy.serverTime && <span className="block text-sm text-muted">{dateTime(copy.serverTime, mine)}</span>}
      </p>
      <div role="status">{syncing && syncing.all > 0 && <p>{t("keep.busy", syncing)}</p>}</div>
      {copy.restricted > 0 && <p>{t("keep.restricted", { count: copy.restricted })}</p>}
      {copy.otherLanguage > 0 && <p>{t("keep.other", { count: copy.otherLanguage })}</p>}
      {copy.refused > 0 && <Notice kind="error">{t("keep.refused")}</Notice>}
      {!syncing && partly && <Notice>{t("keep.part")}</Notice>}
      {!isAway(error) && <ErrorNotice error={error ?? act.error} />}
      <div className="flex flex-wrap gap-2">
        <Button busy={syncing !== null} onClick={() => void sync()}>
          {t("keep.now")}
        </Button>
        {language !== copy.language && (
          <Button busy={act.isPending} onClick={() => act.mutate(() => keepIn(language))}>
            {t("keep.language", { language: name(language) })}
          </Button>
        )}
        <Button busy={act.isPending} onClick={() => act.mutate(removeCopy)}>
          {t("keep.remove")}
        </Button>
      </div>
    </Panel>
  );
}
