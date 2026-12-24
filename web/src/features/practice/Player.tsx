import { CircleCheck, CircleDashed, CircleX, Lightbulb } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { Button, Notice, Panel, Tag } from "@/design/ui";
import { In, Isolated } from "@/features/knowledge/parts";
import { direction, useI18n } from "@/lib/i18n";
import type { Attempt } from "./data";

const RULE = {
  met: { icon: CircleCheck, style: "text-safe" },
  broken: { icon: CircleX, style: "text-danger" },
  missed: { icon: CircleDashed, style: "text-muted" },
} as const;

function Prose({ language, children }: { language: string; children: string }) {
  return (
    <p lang={language} dir={direction(language)} className="max-w-prose">
      <Isolated text={children} language={language} />
    </p>
  );
}

/** What was chosen, and in practice with help what came of it. */
function Said({ attempt }: { attempt: Attempt }) {
  const { t } = useI18n();
  const over = attempt.result !== null;
  // While practising, only the last choice matters. At the end, the whole way is shown.
  const shown = over ? attempt.said : attempt.said.slice(-1);
  if (shown.length === 0) return null;
  const first = attempt.said.length - shown.length;
  return (
    <ol start={first + 1} className="grid gap-4">
      {shown.map((s, i) => (
        <li key={first + i} className="grid gap-1 border-s-4 border-line ps-3">
          {over && <Prose language={attempt.language}>{s.scene}</Prose>}
          <p>
            <span className="text-muted">{t("practice.chose", { n: first + i + 1 })}</span>{" "}
            <strong>
              <In language={attempt.language}>{s.choice}</In>
            </strong>
          </p>
          {s.feedback && <Prose language={attempt.language}>{s.feedback}</Prose>}
        </li>
      ))}
    </ol>
  );
}

function Result({ attempt, result, linked }: { attempt: Attempt; result: NonNullable<Attempt["result"]>; linked: boolean }) {
  const { t } = useI18n();
  return (
    <Panel title={t("practice.why")}>
      <ul className="grid gap-5">
        {result.rules.map((r, i) => {
          const { icon: Icon, style } = RULE[r.state];
          const cited = r.guidance;
          return (
            <li key={i} className="flex gap-3">
              <Icon aria-hidden className={`mt-0.5 size-6 shrink-0 ${style}`} />
              <div className="grid min-w-0 gap-1">
                <p className="font-semibold">
                  <In language={attempt.language}>{r.text}</In>
                </p>
                <p>
                  {t(`practice.${r.state}`)}
                  {r.by !== null && ` ${t("practice.by", { n: r.by })}`}
                </p>
                {r.critical && (
                  <p>
                    <Tag kind="strong">{t("practice.critical")}</Tag>
                  </p>
                )}
                {cited.text !== null ? (
                  <figure className="mt-1 rounded-md bg-paper p-3">
                    <figcaption className="text-sm text-muted">{t(cited.changed ? "practice.guidanceNew" : "practice.guidance")}</figcaption>
                    <blockquote>
                      <Prose language={attempt.language}>{cited.text}</Prose>
                    </blockquote>
                    {linked && cited.guide && (
                      <Link to={`/field/${encodeURIComponent(cited.guide)}`} className="inline-flex min-h-11 items-center">
                        <In language={attempt.language}>{cited.guide_title}</In>
                      </Link>
                    )}
                  </figure>
                ) : (
                  <p className="font-semibold text-danger">{t("practice.gone")}</p>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

/** One attempt, or an author's try. It shows what the service sent and nothing more. */
export function Player({ attempt, busy, linked = true, onChoose, onHint, children }: {
  attempt: Attempt;
  busy: boolean;
  /** Whether the guides can be opened from here. */
  linked?: boolean;
  onChoose: (key: string) => void;
  onHint?: () => void;
  /** What can be done at the end. */
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const here = useRef<HTMLDivElement>(null);
  const made = attempt.said.length;
  const before = useRef(made);
  // After a choice the words change in place, so focus moves to the new part.
  useEffect(() => {
    if (before.current !== made) here.current?.focus();
    before.current = made;
  }, [made]);
  const { scene, result } = attempt;
  return (
    <div className="grid gap-5">
      <Panel title={t("practice.situation")}>
        <Prose language={attempt.language}>{attempt.situation}</Prose>
      </Panel>
      <div ref={here} tabIndex={-1} className="grid gap-5 outline-none">
        {result && (
          <Notice kind={result.passed ? "done" : "info"}>
            <p className="text-lg font-semibold">{t(result.passed ? "practice.passed" : "practice.notPassed")}</p>
            <p>{t("practice.score", { score: result.score, mark: result.pass_mark })}</p>
          </Notice>
        )}
        <Said attempt={attempt} />
        {scene && (
          <Panel>
            <Prose language={attempt.language}>{scene.text}</Prose>
            {scene.hint !== null ? (
              <div className="flex gap-2 rounded-md bg-paper p-3">
                <Lightbulb aria-hidden className="mt-0.5 size-5 shrink-0" />
                <div role="status">
                  <span className="sr-only">{t("practice.hint")}</span>
                  <Prose language={attempt.language}>{scene.hint}</Prose>
                </div>
              </div>
            ) : (
              scene.has_hint && onHint && (
                <div>
                  <Button busy={busy} onClick={onHint}>
                    <Lightbulb aria-hidden className="size-5" />
                    {t("practice.showHint")}
                  </Button>
                </div>
              )
            )}
            <h2 className="text-lg">{t("practice.choose")}</h2>
            <ul className="grid gap-2">
              {scene.choices.map((c) => (
                <li key={c.key}>
                  <Button className="w-full justify-start py-3 text-start" busy={busy} onClick={() => onChoose(c.key)}>
                    <span lang={attempt.language} dir={direction(attempt.language)}>
                      <Isolated text={c.text} language={attempt.language} />
                    </span>
                  </Button>
                </li>
              ))}
            </ul>
          </Panel>
        )}
        {result && <Result attempt={attempt} result={result} linked={linked} />}
        {result && children}
      </div>
    </div>
  );
}
