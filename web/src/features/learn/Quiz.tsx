import { Check, X } from "lucide-react";
import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { Button, ErrorNotice, Notice, Panel, TextField } from "@/design/ui";
import { Isolated } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { direction, useI18n } from "@/lib/i18n";
import { percent, useLearnChange, type StepPath } from "./parts";

export type Asked = Schemas["Asked"];
export type Given = Schemas["AnswerIn"];
type Done = Schemas["QuizDone"];

export const isAnswered = (given: Given | undefined) => Boolean(given?.choices?.length) || typeof given?.number === "number";

/** One question. The answers are not in the page: the service has them. */
export function QuestionField({ asked, language, given, onChange, number }: {
  asked: Asked;
  language: string;
  given: Given | undefined;
  onChange: (given: Given) => void;
  number?: number;
}) {
  const { t } = useI18n();
  const chosen = given?.choices ?? [];
  const prompt = (
    <span lang={language} dir={direction(language)}>
      {number !== undefined && <bdi>{number}. </bdi>}
      <Isolated text={asked.prompt} language={language} />
    </span>
  );
  if (asked.kind === "number") {
    return (
      <fieldset className="grid gap-2">
        <legend className="text-lg font-semibold">{prompt}</legend>
        <div className="max-w-60">
          <TextField
            label={t("quiz.number")}
            inputMode="decimal"
            autoComplete="off"
            dir="ltr"
            onChange={(e) => {
              const value = e.target.value.trim().replace(",", ".");
              onChange({ question_id: asked.id, number: /^[-+]?(\d+\.?\d*|\.\d+)$/.test(value) ? Number(value) : null });
            }}
          />
        </div>
      </fieldset>
    );
  }
  const many = asked.kind === "multiple";
  return (
    <fieldset className="grid gap-1">
      <legend className="text-lg font-semibold">{prompt}</legend>
      <p className="text-sm text-muted">{t(many ? "quiz.many" : "quiz.one")}</p>
      {asked.choices.map((c) => (
        <label key={c.id} className="flex min-h-11 items-center gap-3 rounded-md px-1 hover:bg-paper">
          <input
            type={many ? "checkbox" : "radio"}
            name={asked.id}
            checked={chosen.includes(c.id)}
            onChange={() => {
              const rest = chosen.filter((x) => x !== c.id);
              const choices = !many ? [c.id] : chosen.includes(c.id) ? rest : [...chosen, c.id];
              onChange({ question_id: asked.id, choices });
            }}
            className="size-5 shrink-0 accent-brand"
          />
          <span lang={language} dir={direction(language)}>
            <Isolated text={c.text} language={language} />
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function Results({ done, needed, language }: { done: Done; needed: number; language: string }) {
  const { t } = useI18n();
  const words = (text: string) => <Isolated text={text} language={language} />;
  return (
    <div className="grid gap-4">
      <Notice kind={done.passed ? "done" : "error"}>
        <p className="font-semibold">
          {t(done.passed ? "quiz.passed" : "quiz.failed", { percent: percent(done.score), needed })}
        </p>
        {!done.passed && done.attempts_left === 0 && <p>{t("quiz.noneLeft")}</p>}
      </Notice>
      {done.results.length > 0 && (
        <ol className="grid gap-4">
          {done.results.map((r) => (
            <li key={r.id} className="grid gap-1 border-s-4 border-line ps-3">
              <p className="font-semibold" lang={language} dir={direction(language)}>
                {words(r.prompt)}
              </p>
              <p className={`flex items-center gap-1.5 font-semibold ${r.right ? "text-safe" : "text-danger"}`}>
                {r.right ? <Check aria-hidden className="size-5" /> : <X aria-hidden className="size-5" />}
                {t(r.right ? "quiz.right" : "quiz.wrong")}
              </p>
              {!r.right && (
                <div>
                  {t("quiz.answer")}
                  <p lang={language} dir={direction(language)} className="whitespace-pre-line font-semibold">
                    {words(r.answer)}
                  </p>
                </div>
              )}
              {r.explanation && (
                <p lang={language} dir={direction(language)}>
                  {words(r.explanation)}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function Quiz({ quiz, done: passed, language, path }: { quiz: Schemas["QuizState"]; done: boolean; language: string; path: StepPath }) {
  const { t } = useI18n();
  const [asked, setAsked] = useState<Asked[]>(quiz.asked);
  const [given, setGiven] = useState<Record<string, Given>>({});
  const [result, setResult] = useState<Done | null>(null);
  const [missing, setMissing] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (result) top.current?.focus();
  }, [result]);
  const params = { path };
  const start = useLearnChange<Schemas["QuizState"]>((now) => {
    setAsked(now.asked);
    setGiven({});
    setResult(null);
  });
  const send = useLearnChange<Done>((now) => {
    setResult(now);
    setAsked([]);
  });
  const begin = () => start.mutate(() => unwrap(client.POST("/api/learn/courses/{course_id}/steps/{step_id}/quiz", { params })));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const incomplete = asked.some((q) => !isAnswered(given[q.id]));
    setMissing(incomplete);
    if (incomplete || send.isPending) return;
    const body = { answers: Object.values(given) };
    send.mutate(() => unwrap(client.POST("/api/learn/courses/{course_id}/steps/{step_id}/quiz/answers", { params, body })));
  };
  const left = result ? result.attempts_left : quiz.attempts_allowed ? quiz.attempts_allowed - quiz.attempts_used : null;

  if (asked.length > 0) {
    return (
      <Panel>
        <form className="grid gap-7" onSubmit={submit} noValidate>
          {asked.map((q, i) => (
            <QuestionField key={q.id} asked={q} number={i + 1} language={language} given={given[q.id]} onChange={(g) => setGiven({ ...given, [q.id]: g })} />
          ))}
          <ErrorNotice error={send.error} />
          {missing && <Notice kind="error">{t("quiz.missing")}</Notice>}
          <div>
            <Button type="submit" kind="primary" busy={send.isPending}>
              {t("quiz.submit")}
            </Button>
          </div>
        </form>
      </Panel>
    );
  }
  return (
    <Panel>
      <div ref={top} tabIndex={-1} className="outline-none">
        {result ? (
          <Results done={result} needed={quiz.pass_percent} language={language} />
        ) : (
          <p>{t("quiz.facts", { n: quiz.questions, percent: quiz.pass_percent })}</p>
        )}
      </div>
      <ErrorNotice error={start.error} />
      {left !== null && left > 0 && !passed && <p>{t("quiz.left", { n: left })}</p>}
      {left === 0 && !result && !passed && <Notice>{t("quiz.noneLeft")}</Notice>}
      {left !== 0 && (
        <div>
          <Button kind={passed || result?.passed ? "plain" : "primary"} busy={start.isPending} onClick={begin}>
            {t(result || quiz.attempts_used > 0 ? "quiz.again" : "quiz.start")}
          </Button>
        </div>
      )}
    </Panel>
  );
}
