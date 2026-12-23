import { useQuery } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router";
import { ErrorNotice, Loading, Notice, Page, Panel } from "@/design/ui";
import { client, unwrap } from "@/lib/api";
import { direction, useI18n } from "@/lib/i18n";
import { useKeys } from "./data";
import { GuideText, Isolated, LanguageName, LanguageSelect } from "./parts";

/** The answer that the reading service gives, drawn with the parts that readers get. */
export function Component() {
  const { key: guideKey = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const { t } = useI18n();
  const key = useKeys();
  const language = search.get("language") ?? "en";
  const answer = useQuery({
    queryKey: key("answer", guideKey, language),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/knowledge/guides/{key}", { params: { path: { key: guideKey }, query: { language } }, signal })),
  });
  const a = answer.data;
  return (
    <Page title={t("preview.title")}>
      <Panel>
        <div className="sm:max-w-xs">
          <LanguageSelect label={t("preview.language")} value={language} onChange={(e) => setSearch({ language: e.target.value }, { replace: true })} />
        </div>
      </Panel>
      {answer.error && <ErrorNotice error={answer.error} onRetry={() => void answer.refetch()} />}
      {answer.isPending && <Loading />}
      {a && a.outcome !== "answer" && a.reason && (
        <Notice kind="error">
          <p>{t(a.reason_detail === "suspended" ? "preview.paused" : `preview.${a.reason}`)}</p>
          {a.available_languages && (
            <ul className="ms-5 list-disc">
              {a.available_languages.map((code) => (
                <li key={code}>
                  <LanguageName code={code} />
                </li>
              ))}
            </ul>
          )}
        </Notice>
      )}
      {a?.outcome === "answer" && (
        <Panel>
          <h2 lang={language} dir={direction(language)} className="text-xl">
            <Isolated text={a.title ?? ""} language={language} />
          </h2>
          <GuideText language={language} lines={a.content ?? []} />
          {a.escalation_route && (
            <p className="border-s-4 border-mandatory ps-3 font-semibold">
              {t("preview.help", { route: "" })}
              <span lang={language} dir={direction(language)}>
                {a.escalation_route}
              </span>
            </p>
          )}
          {a.source_citation && (
            <p className="text-sm text-muted">
              {t("preview.source", { document: a.source_citation.document_key, revision: a.source_citation.revision })}
              {a.source_citation.section && `, ${t("preview.section", { section: a.source_citation.section })}`}
            </p>
          )}
        </Panel>
      )}
    </Page>
  );
}
