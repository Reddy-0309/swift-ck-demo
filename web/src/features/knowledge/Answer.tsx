import { Volume2 } from "lucide-react";
import type { ReactNode } from "react";
import { Button, Notice, Panel } from "@/design/ui";
import type { Schemas } from "@/lib/api";
import { direction, useI18n } from "@/lib/i18n";
import { GuideText, Isolated, LanguageName } from "./parts";

export type Reply = Schemas["C2KnowledgeResponse"];

/**
 * One reply from the reading service, for a worker. Either the approved words, or why there are
 * none and what to do next. Another language is offered, never chosen for the person.
 */
export function Answer({
  reply,
  language,
  onLanguage,
  children,
}: {
  reply: Reply;
  /** The language that was asked for. */
  language: string;
  onLanguage: (code: string) => void;
  /** Added under the reasons when there is no answer. */
  children?: ReactNode;
}) {
  const { t, language: mine, dir } = useI18n();
  // Headings and hints follow the interface, also inside screens that are marked as English.
  return (
    <div lang={mine} dir={dir} className="grid gap-4">
      {reply.outcome === "answer" ? (
        <Found reply={reply} language={language} />
      ) : (
        reply.reason && (
          <Notice kind="error">
            <p className="font-semibold">{t(reply.reason_detail === "suspended" ? "answer.paused" : `answer.${reply.reason}`)}</p>
            {reply.available_languages && (
              <ul className="my-2 flex flex-wrap gap-2">
                {reply.available_languages.map((code) => (
                  <li key={code}>
                    <Button onClick={() => onLanguage(code)}>
                      <LanguageName code={code} />
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            <p>{t("answer.next")}</p>
            {children}
          </Notice>
        )
      )}
    </div>
  );
}

function Found({ reply, language }: { reply: Reply; language: string }) {
  const { t } = useI18n();
  const source = reply.source_citation;
  const audio = reply.media_refs?.filter((m) => m.type === "audio") ?? [];
  return (
    <Panel>
      <h2 lang={language} dir={direction(language)} className="text-xl">
        <Isolated text={reply.title ?? ""} language={language} />
      </h2>
      {audio.map((m) => (
        <div key={m.media_id}>
          <p className="flex items-center gap-2 font-semibold">
            <Volume2 aria-hidden className="size-5" />
            {t("answer.listen")}
          </p>
          {/* eslint-disable-next-line jsx-a11y/media-has-caption -- the recording reads out the text below */}
          <audio controls preload="none" src={m.rendition_uri} className="w-full" aria-label={t("answer.listen")} />
        </div>
      ))}
      <GuideText language={language} lines={reply.content ?? []} />
      {reply.escalation_route && (
        <div className="border-s-4 border-mandatory ps-3">
          <p className="font-bold">{t("answer.help")}</p>
          <p lang={language} dir={direction(language)}>
            <Isolated text={reply.escalation_route} language={language} />
          </p>
        </div>
      )}
      {source && (
        <p className="text-sm text-muted">
          {t("answer.source")}: <bdi>{source.document_key}</bdi>, {t("answer.revision")} <bdi>{source.revision}</bdi>
          {source.section && (
            <>
              , <bdi>{source.section}</bdi>
            </>
          )}
        </p>
      )}
    </Panel>
  );
}
