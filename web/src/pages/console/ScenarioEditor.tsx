import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../lib/api";
import type { ContextCodeRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, ErrorNotice, Field, Notice, PageHeader, Panel, useToast } from "../../ui/kit";

interface Choice {
  id: string;
  label: string;
  consequence: string;
  feedback: string;
  rule_results: Record<string, boolean>;
}
interface Variant {
  prompt: string;
  hints: string[];
  choices: Choice[];
}
interface Draft {
  scenario_key: string;
  title: string;
  task_id: string;
  linked_object_key: string;
  situation: string;
  rules: { id: string; description: string }[];
  guided: Variant;
  independent: Variant;
  translations: Record<string, unknown>;
}
interface Stored {
  scenario_key: string;
  title: string;
  task_id: string | null;
  linked_object_key: string | null;
  definition: Omit<Draft, "scenario_key" | "title" | "task_id" | "linked_object_key">;
}

const LETTERS = "ABCDEFGH";
const emptyChoice = (i: number, rules: string[]): Choice => ({ id: LETTERS[i] ?? `C${i + 1}`, label: "", consequence: "", feedback: "", rule_results: Object.fromEntries(rules.map((r) => [r, false])) });

function blank(): Draft {
  const rules = ["R1", "R2"];
  return {
    scenario_key: "",
    title: "",
    task_id: "",
    linked_object_key: "",
    situation: "",
    rules: rules.map((id) => ({ id, description: "" })),
    guided: { prompt: "", hints: [""], choices: [0, 1, 2].map((i) => emptyChoice(i, rules)) },
    independent: { prompt: "", hints: [], choices: [0, 1, 2].map((i) => emptyChoice(i, rules)) },
    translations: {},
  };
}

function problems(d: Draft): string[] {
  const out: string[] = [];
  if (!/^[a-z0-9][a-z0-9-]{2,}$/.test(d.scenario_key)) out.push("Give the scenario a code of lowercase letters, numbers and dashes.");
  if (!d.title.trim()) out.push("Add a title.");
  if (!d.task_id) out.push("Choose the task it practises.");
  if (!d.linked_object_key) out.push("Choose the guide it practises.");
  if (!d.situation.trim()) out.push("Describe the situation.");
  if (d.rules.some((r) => !r.description.trim())) out.push("Every rule needs a description.");
  (["guided", "independent"] as const).forEach((k) => {
    const v = d[k];
    const name = k === "guided" ? "Guided" : "Unseen";
    if (!v.prompt.trim()) out.push(`${name}: add the question.`);
    if (v.choices.length < 2) out.push(`${name}: add at least two choices.`);
    if (v.choices.some((c) => !c.label.trim() || !c.consequence.trim() || !c.feedback.trim())) out.push(`${name}: fill in every choice, what happens and the feedback.`);
    if (!v.choices.some((c) => Object.values(c.rule_results).every(Boolean))) out.push(`${name}: at least one choice must meet every rule.`);
  });
  if (d.independent.prompt.trim() && d.independent.prompt.trim() === d.guided.prompt.trim()) out.push("The unseen question must differ from the guided one.");
  return out;
}

function VariantEditor({ title, blurb, v, rules, onChange, hints }: { title: string; blurb: string; v: Variant; rules: { id: string; description: string }[]; onChange: (v: Variant) => void; hints: boolean }) {
  const setChoice = (i: number, patch: Partial<Choice>) => onChange({ ...v, choices: v.choices.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  return (
    <Panel title={title}>
      <div className="stack">
        <p className="muted small" style={{ margin: 0 }}>{blurb}</p>
        <Field label="Question">
          <textarea rows={2} value={v.prompt} onChange={(e) => onChange({ ...v, prompt: e.target.value })} />
        </Field>
        {hints && (
          <Field label="Hints" hint="Shown one at a time. Using a hint is recorded.">
            <div className="stack-sm">
              {v.hints.map((h, i) => (
                <div key={i} className="row" style={{ gap: 8 }}>
                  <input value={h} onChange={(e) => onChange({ ...v, hints: v.hints.map((x, j) => (j === i ? e.target.value : x)) })} />
                  <Button variant="ghost" size="sm" aria-label="Remove hint" onClick={() => onChange({ ...v, hints: v.hints.filter((_, j) => j !== i) })}><Icon name="x" size={14} /></Button>
                </div>
              ))}
              <div><Button variant="secondary" size="sm" onClick={() => onChange({ ...v, hints: [...v.hints, ""] })}><Icon name="plus" size={14} />Add a hint</Button></div>
            </div>
          </Field>
        )}
        {v.choices.map((c, i) => (
          <div key={i} className="panel" style={{ padding: 12 }}>
            <div className="row between">
              <strong>Choice {c.id}</strong>
              {v.choices.length > 2 && <Button variant="ghost" size="sm" onClick={() => onChange({ ...v, choices: v.choices.filter((_, j) => j !== i).map((x, j) => ({ ...x, id: LETTERS[j] ?? x.id })) })}>Remove</Button>}
            </div>
            <div className="stack">
              <Field label="What the worker chooses"><input value={c.label} onChange={(e) => setChoice(i, { label: e.target.value })} /></Field>
              <Field label="What happens next"><input value={c.consequence} onChange={(e) => setChoice(i, { consequence: e.target.value })} /></Field>
              <Field label="Feedback"><input value={c.feedback} onChange={(e) => setChoice(i, { feedback: e.target.value })} /></Field>
              <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
                <legend className="small muted">This choice meets</legend>
                <div className="row wrap" style={{ gap: 12 }}>
                  {rules.map((r) => (
                    <label key={r.id} className="row" style={{ gap: 6 }}>
                      <input type="checkbox" checked={!!c.rule_results[r.id]} onChange={(e) => setChoice(i, { rule_results: { ...c.rule_results, [r.id]: e.target.checked } })} />
                      {r.id}{r.description ? `: ${r.description}` : ""}
                    </label>
                  ))}
                </div>
              </fieldset>
            </div>
          </div>
        ))}
        {v.choices.length < LETTERS.length && (
          <div><Button variant="secondary" size="sm" onClick={() => onChange({ ...v, choices: [...v.choices, emptyChoice(v.choices.length, rules.map((r) => r.id))] })}><Icon name="plus" size={14} />Add a choice</Button></div>
        )}
      </div>
    </Panel>
  );
}

export default function ScenarioEditor() {
  const { id } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(blank);
  const stored = useQuery(() => (id ? api.get<Stored & { version: number }>(`/scenarios/${id}/definition`) : Promise.resolve(null)), [id]);
  const tasks = useQuery(() => api.get<ContextCodeRow[]>("/context-codes"), []);
  const guides = useQuery(() => api.get<{ object_key: string; title: string }[]>("/objects"), []);
  const save = useAction<{ version: number }>();
  const hadTranslations = !!stored.data && Object.keys(stored.data.definition.translations ?? {}).length > 0;

  useEffect(() => {
    const s = stored.data;
    if (!s) return;
    setDraft({ scenario_key: s.scenario_key, title: s.title, task_id: s.task_id ?? "", linked_object_key: s.linked_object_key ?? "", ...s.definition, translations: {} });
  }, [stored.data]);

  const issues = useMemo(() => problems(draft), [draft]);
  const taskOptions = (tasks.data ?? []).filter((c) => c.kind === "task");

  // Keep every choice's rule map in step when rules are added or removed.
  function setRules(rules: { id: string; description: string }[]) {
    const ids = rules.map((r) => r.id);
    const fix = (v: Variant): Variant => ({ ...v, choices: v.choices.map((c) => ({ ...c, rule_results: Object.fromEntries(ids.map((r) => [r, c.rule_results[r] ?? false])) })) });
    setDraft({ ...draft, rules, guided: fix(draft.guided), independent: fix(draft.independent) });
  }

  function submit() {
    const { scenario_key, title, task_id, linked_object_key, ...rest } = draft;
    // Blank hint rows are dropped rather than saved.
    const definition = { ...rest, guided: { ...rest.guided, hints: rest.guided.hints.map((h) => h.trim()).filter(Boolean) } };
    void save.run(() => api.post<{ version: number }>("/scenarios", { scenario_key, title: title.trim(), task_id, linked_object_key, definition }), (r) => {
      toast(`Saved as version ${r.version}`);
      navigate("/practice");
    });
  }

  return (
    <div className="page">
      <PageHeader
        title={id ? "Edit scenario" : "New scenario"}
        subtitle="Write a situation, the rules a good answer follows, and the choices a worker might make."
        actions={<Link to="/practice" className="btn btn-secondary">Cancel</Link>}
      />
      <ErrorNotice error={stored.error ?? save.error} />
      {id && <Notice>Saving creates a new version. Earlier attempts stay linked to the version they were made on.</Notice>}
      {hadTranslations && <Notice tone="warn">This scenario has translations. Changing the wording or choices means they must be written again and reviewed by a native speaker.</Notice>}
      <div className="stack" style={{ gap: 16 }}>
        <Panel title="About">
          <div className="stack">
            <Field label="Title"><input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} /></Field>
            <Field label="Code" hint="Saving with an existing code adds a new version.">
              <input value={draft.scenario_key} readOnly={!!id} onChange={(e) => setDraft({ ...draft, scenario_key: e.target.value.toLowerCase() })} />
            </Field>
            <Field label="Task it practises">
              <select value={draft.task_id} onChange={(e) => setDraft({ ...draft, task_id: e.target.value })}>
                <option value="">Choose a task…</option>
                {taskOptions.map((t) => <option key={t.code} value={t.code}>{t.label}</option>)}
              </select>
            </Field>
            <Field label="Guide it practises" hint="Workers see this guide's approved steps after they answer.">
              <select value={draft.linked_object_key} onChange={(e) => setDraft({ ...draft, linked_object_key: e.target.value })}>
                <option value="">Choose a guide…</option>
                {(guides.data ?? []).map((g) => <option key={g.object_key} value={g.object_key}>{g.title}</option>)}
              </select>
            </Field>
            <Field label="Situation"><textarea rows={2} value={draft.situation} onChange={(e) => setDraft({ ...draft, situation: e.target.value })} /></Field>
          </div>
        </Panel>
        <Panel title="Rules a good answer follows">
          <div className="stack-sm">
            {draft.rules.map((r, i) => (
              <div key={r.id} className="row" style={{ gap: 8 }}>
                <strong style={{ width: 32 }}>{r.id}</strong>
                <input aria-label={`Rule ${r.id}`} value={r.description} onChange={(e) => setRules(draft.rules.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)))} />
                {draft.rules.length > 1 && <Button variant="ghost" size="sm" aria-label={`Remove ${r.id}`} onClick={() => setRules(draft.rules.filter((_, j) => j !== i).map((x, j) => ({ ...x, id: `R${j + 1}` })))}><Icon name="x" size={14} /></Button>}
              </div>
            ))}
            <div><Button variant="secondary" size="sm" onClick={() => setRules([...draft.rules, { id: `R${draft.rules.length + 1}`, description: "" }])}><Icon name="plus" size={14} />Add a rule</Button></div>
          </div>
        </Panel>
        <VariantEditor title="Guided question" blurb="Workers can open hints and the guide while they answer. Attempts are recorded as assisted." v={draft.guided} rules={draft.rules} hints onChange={(guided) => setDraft({ ...draft, guided })} />
        <VariantEditor title="Unseen question" blurb="A different situation for the same rules, with no hints. Attempts are recorded separately." v={draft.independent} rules={draft.rules} hints={false} onChange={(independent) => setDraft({ ...draft, independent })} />
        {issues.length > 0 && (
          <Notice tone="warn">
            To save: <ul style={{ margin: "4px 0 0 18px" }}>{issues.map((m) => <li key={m}>{m}</li>)}</ul>
          </Notice>
        )}
        <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
          <Link to="/practice" className="btn btn-secondary">Cancel</Link>
          <Button busy={save.busy} disabled={issues.length > 0} onClick={submit}>Save scenario</Button>
        </div>
      </div>
    </div>
  );
}
