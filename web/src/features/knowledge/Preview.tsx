import { useParams, useSearchParams } from "react-router";
import { ErrorNotice, Loading, Page, Panel } from "@/design/ui";
import { useI18n } from "@/lib/i18n";
import { Answer } from "./Answer";
import { useAnswer } from "./data";
import { LanguageSelect } from "./parts";

/** The answer that the reading service gives, drawn with the parts that readers get. */
export function Component() {
  const { key: guideKey = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const { t } = useI18n();
  const language = search.get("language") ?? "en";
  const choose = (code: string) => setSearch({ language: code }, { replace: true });
  const answer = useAnswer(guideKey, language);
  return (
    <Page title={t("preview.title")}>
      <Panel>
        <div className="sm:max-w-xs">
          <LanguageSelect label={t("preview.language")} value={language} onChange={(e) => choose(e.target.value)} />
        </div>
      </Panel>
      {answer.error && <ErrorNotice error={answer.error} onRetry={() => void answer.refetch()} />}
      {answer.isPending && <Loading />}
      {answer.data && <Answer reply={answer.data} language={language} onLanguage={choose} />}
    </Page>
  );
}
