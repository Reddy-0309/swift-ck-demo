import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../lib/api";
import { LANGUAGE_NAMES, isLanguage, type Block, type ScenarioRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { useField } from "../../layouts/FieldLayout";
import { Icon } from "../../ui/icons";
import { Procedure } from "../../ui/Procedure";
import { Button, ErrorNotice } from "../../ui/kit";

type Mode = "guided" | "independent";

interface View {
  situation: string;
  prompt: string;
  choices: { id: string; label: string }[];
  hints: string[];
  language?: string;
}

interface Result {
  correct: boolean;
  consequence: string;
  feedback: string;
  rule_results: { rule_id: string; description: string; met: boolean }[];
  approved_guidance: { title: string; content: Block[] } | null;
}

function Runner({ scenarioId, mode }: { scenarioId: string; mode: Mode }) {
  const { t, language } = useField();
  const view = useQuery(() => api.get<View>(`/scenarios/${scenarioId}/${mode}?language=${language}`), [scenarioId, mode, language]);
  const [choice, setChoice] = useState("");
  const [hints, setHints] = useState(0);
  const action = useAction<Result>();
  const result = action.result;
  const v = view.data;

  if (result) {
    return (
      <div className="stack">
        <div className={`result ${result.correct ? "ok" : "bad"}`}>
          <h2>{result.correct ? t.correct : t.incorrect}</h2>
          <p>{result.consequence}</p>
          <p style={{ marginTop: 8 }}>{result.feedback}</p>
        </div>
        <div>
          <p className="question">{t.rules}</p>
          <ul className="rules">
            {result.rule_results.map((r) => (
              <li key={r.rule_id}>
                <span className={r.met ? "ok" : "bad"}>
                  <Icon name={r.met ? "check" : "x"} />
                </span>
                {r.description}
              </li>
            ))}
          </ul>
        </div>
        {result.approved_guidance && (
          <div>
            <p className="question">{t.approvedGuidance}</p>
            <Procedure blocks={result.approved_guidance.content} lang="en" />
          </div>
        )}
        <Button
          variant="secondary"
          size="lg"
          onClick={() => {
            action.reset();
            setChoice("");
            setHints(0);
          }}
        >
          {t.tryAgain}
        </Button>
      </div>
    );
  }

  if (!v) return view.error ? <ErrorNotice error={view.error} /> : <p className="muted">…</p>;
  const shown = v.language && isLanguage(v.language) ? v.language : language;
  return (
    <div className="stack">
      {shown !== language && (
        <div className="notice">
          <Icon name="globe" size={16} />
          <div>
            {t.notInLanguage} {LANGUAGE_NAMES[shown].native}
          </div>
        </div>
      )}
      <p style={{ fontSize: 16 }} lang={shown}>
        {v.situation}
      </p>
      <p className="question" style={{ margin: 0 }}>
        {v.prompt}
      </p>
      <div className="stack-sm" role="radiogroup" aria-label={t.choose}>
        {v.choices.map((c) => (
          <label key={c.id} className={`choice${choice === c.id ? " selected" : ""}`}>
            <input type="radio" name="choice" value={c.id} checked={choice === c.id} onChange={() => setChoice(c.id)} />
            <span>{c.label}</span>
          </label>
        ))}
      </div>
      {mode === "guided" && (
        <div className="stack-sm">
          {v.hints.slice(0, hints).map((h) => (
            <div key={h} className="notice">
              <Icon name="info" size={16} />
              <div>{h}</div>
            </div>
          ))}
          {hints < v.hints.length && (
            <Button variant="ghost" onClick={() => setHints((h) => h + 1)}>
              {t.showHint}
            </Button>
          )}
        </div>
      )}
      <ErrorNotice error={action.error} />
      <Button
        size="lg"
        disabled={!choice}
        busy={action.busy}
        onClick={() =>
          void action.run(() => api.post<Result>(`/scenarios/${scenarioId}/attempts`, { variant: mode, choice_id: choice, hints_used: hints, language: shown }))
        }
      >
        {t.submitDecision}
      </Button>
    </div>
  );
}

export default function FieldPractice() {
  const { t } = useField();
  const [params, setParams] = useSearchParams();
  const list = useQuery(() => api.get<ScenarioRow[]>("/scenarios"), []);
  const scenarios = list.data ?? [];
  const selected = scenarios.find((s) => s.id === params.get("scenario"));
  const mode: Mode = params.get("mode") === "independent" ? "independent" : "guided";

  if (selected) {
    return (
      <>
        <button type="button" className="link-btn row small" style={{ marginBottom: 12 }} onClick={() => setParams({})}>
          <Icon name="chevronLeft" size={16} />
          {t.back}
        </button>
        <h1>{selected.title}</h1>
        <p className="muted" style={{ margin: "4px 0 20px" }}>
          {mode === "guided" ? `${t.guided} · ${t.guidedHint}` : `${t.independent} · ${t.independentHint}`}
        </p>
        <Runner key={`${selected.id}-${mode}`} scenarioId={selected.id} mode={mode} />
      </>
    );
  }

  return (
    <>
      <h1>{t.practice}</h1>
      <p className="muted" style={{ margin: "4px 0 20px" }}>
        {t.practiceIntro}
      </p>
      <ErrorNotice error={list.error} />
      {list.data && scenarios.length === 0 && <p className="muted">{t.noTasks}</p>}
      {scenarios.map((s) => (
        <div key={s.id} className="stack-sm" style={{ marginBottom: 20 }}>
          <h2>{s.title}</h2>
          <button type="button" className="tile" onClick={() => setParams({ scenario: s.id, mode: "guided" })}>
            <span className="tile-icon">
              <Icon name="target" size={22} />
            </span>
            <span style={{ flex: 1 }}>
              <strong style={{ display: "block" }}>{t.guided}</strong>
              <span className="muted">{t.guidedHint}</span>
            </span>
            <Icon name="chevronRight" />
          </button>
          <button type="button" className="tile" onClick={() => setParams({ scenario: s.id, mode: "independent" })}>
            <span className="tile-icon">
              <Icon name="shield" size={22} />
            </span>
            <span style={{ flex: 1 }}>
              <strong style={{ display: "block" }}>{t.independent}</strong>
              <span className="muted">{t.independentHint}</span>
            </span>
            <Icon name="chevronRight" />
          </button>
        </div>
      ))}
    </>
  );
}
