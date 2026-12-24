import { useState, type SyntheticEvent } from "react";
import { Button, Check, ErrorNotice, Loading, Notice, Panel, SelectField, TextArea, TextField } from "@/design/ui";
import { moved, RowTools } from "@/features/courses/parts";
import { useChange } from "@/features/knowledge/data";
import { LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { same } from "@/lib/draft";
import { direction, useI18n } from "@/lib/i18n";
import { useUnsaved } from "@/lib/useUnsaved";
import { bodyOf, newKey, useCitable, type Body, type Option, type Rule, type Scene, type Version } from "./data";

type Guides = NonNullable<ReturnType<typeof useCitable>["data"]>;
const written = (language: string) => ({ lang: language, dir: direction(language) });

function RuleRow({ rule, guides, language, onChange }: { rule: Rule; guides: Guides; language: string; onChange: (change: Partial<Rule>) => void }) {
  const { t } = useI18n();
  const guide = guides.find((g) => g.id === rule.guide_id);
  return (
    <div className="grid gap-3">
      <TextField label={t("scenarios.rule")} maxLength={300} value={rule.text} {...written(language)} onChange={(e) => onChange({ text: e.target.value })} />
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField label={t("scenarios.guide")} value={guide?.id ?? ""} onChange={(e) => onChange({ guide_id: e.target.value || null, block_key: null })}>
          <option value="">{t("intake.choose")}</option>
          {guides.map((g) => (
            <option key={g.id} value={g.id} lang={language}>
              {g.title}
            </option>
          ))}
        </SelectField>
        <SelectField label={t("scenarios.block")} value={rule.block_key ?? ""} disabled={!guide} onChange={(e) => onChange({ block_key: e.target.value || null })}>
          <option value="">{t("intake.choose")}</option>
          {guide?.blocks.map((b) => (
            <option key={b.key} value={b.key} lang={language}>
              {named(t, "block", b.type)}: {b.text}
            </option>
          ))}
        </SelectField>
      </div>
      <Check label={t("scenarios.critical")} checked={rule.critical} onChange={(e) => onChange({ critical: e.target.checked })} />
    </div>
  );
}

type Effect = "none" | "meets" | "breaks";

function ChoiceRow({ choice, body, scene, language, onChange }: { choice: Option; body: Body; scene: string; language: string; onChange: (change: Partial<Option>) => void }) {
  const { t } = useI18n();
  const effect = (key: string): Effect => (choice.breaks.includes(key) ? "breaks" : choice.meets.includes(key) ? "meets" : "none");
  const set = (key: string, to: Effect) => {
    const others = (list: string[]) => list.filter((x) => x !== key);
    onChange({
      meets: to === "meets" ? [...others(choice.meets), key] : others(choice.meets),
      breaks: to === "breaks" ? [...others(choice.breaks), key] : others(choice.breaks),
    });
  };
  return (
    <div className="grid gap-3">
      <TextField label={t("scenarios.choiceText")} maxLength={300} value={choice.text} {...written(language)} onChange={(e) => onChange({ text: e.target.value })} />
      <TextArea label={t("scenarios.feedback")} maxLength={2000} value={choice.feedback} {...written(language)} onChange={(e) => onChange({ feedback: e.target.value })} />
      <SelectField label={t("scenarios.next")} value={choice.next ?? ""} onChange={(e) => onChange({ next: e.target.value || null })}>
        <option value="">{t("scenarios.ends")}</option>
        {body.scenes.map((x, i) => x.key !== scene && (
          <option key={x.key} value={x.key}>
            {t("scenarios.sceneN", { n: i + 1 })}
          </option>
        ))}
      </SelectField>
      {body.rules.length > 0 && (
        <fieldset className="grid gap-3 sm:grid-cols-2">
          <legend className="mb-1 font-semibold">{t("scenarios.effects")}</legend>
          {body.rules.map((r, i) => (
            <SelectField key={r.key} label={r.text || t("scenarios.ruleN", { n: i + 1 })} value={effect(r.key)} onChange={(e) => set(r.key, e.target.value as Effect)}>
              <option value="none">{t("scenarios.effect.none")}</option>
              <option value="meets">{t("scenarios.effect.meets")}</option>
              <option value="breaks">{t("scenarios.effect.breaks")}</option>
            </SelectField>
          ))}
        </fieldset>
      )}
    </div>
  );
}

function SceneRow({ scene, body, name, language, onChange }: { scene: Scene; body: Body; name: string; language: string; onChange: (change: Partial<Scene>) => void }) {
  const { t } = useI18n();
  const { choices } = scene;
  return (
    <>
      <TextArea label={t("scenarios.sceneText")} maxLength={2000} value={scene.text} {...written(language)} onChange={(e) => onChange({ text: e.target.value })} />
      <TextArea label={t("scenarios.hint")} hint={t("scenarios.hintHelp")} maxLength={2000} value={scene.hint} {...written(language)} onChange={(e) => onChange({ hint: e.target.value })} />
      {choices.map((c, i) => {
        const label = t("scenarios.choiceN", { n: i + 1 });
        return (
          <section key={c.key} aria-label={`${name}, ${label}`} className="grid gap-3 border-s-4 border-line ps-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3>{label}</h3>
              <RowTools
                name={`${name}, ${label}`}
                first={i === 0}
                last={i === choices.length - 1}
                onMove={(by) => onChange({ choices: moved(choices, i, by) })}
                onRemove={() => onChange({ choices: choices.filter((x) => x.key !== c.key) })}
              />
            </div>
            <ChoiceRow
              choice={c}
              body={body}
              scene={scene.key}
              language={language}
              onChange={(change) => onChange({ choices: choices.map((x) => (x.key === c.key ? { ...x, ...change } : x)) })}
            />
          </section>
        );
      })}
      {choices.length < 6 && (
        <div>
          <Button
            aria-label={`${t("scenarios.addChoice")}: ${name}`}
            onClick={() => onChange({ choices: [...choices, { key: newKey("c", choices), text: "", feedback: "", next: null, meets: [], breaks: [] }] })}
          >
            {t("scenarios.addChoice")}
          </Button>
        </div>
      )}
    </>
  );
}

const draftOf = (v: Version) => ({ title: v.title, language: v.language, body: bodyOf(v) });

export function Editor({ version }: { version: Version }) {
  const { t } = useI18n();
  const [start, setStart] = useState(() => draftOf(version));
  const [draft, setDraft] = useState(start);
  // Counted here, because the page may load again while somebody types.
  const [row, setRow] = useState(version.row_version);
  const dirty = !same(draft, start);
  useUnsaved(dirty);
  const guides = useCitable(draft.language);
  const save = useChange<unknown>(() => {
    setRow(row + 1);
    setStart(draft);
  });
  const { body, language } = draft;
  const set = (change: Partial<Body>) => setDraft({ ...draft, body: { ...body, ...change } });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const sent = { ...draft, row_version: row };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/scenario-versions/{version_id}", { params: { path: { version_id: version.id } }, body: sent })));
  };
  const removeRule = (key: string) =>
    set({
      rules: body.rules.filter((r) => r.key !== key),
      scenes: body.scenes.map((x) => ({
        ...x,
        choices: x.choices.map((c) => ({ ...c, meets: c.meets.filter((k) => k !== key), breaks: c.breaks.filter((k) => k !== key) })),
      })),
    });
  const removeScene = (key: string) =>
    set({
      scenes: body.scenes.filter((x) => x.key !== key).map((x) => ({ ...x, choices: x.choices.map((c) => (c.next === key ? { ...c, next: null } : c)) })),
      start: body.start === key ? null : body.start,
      independent_start: body.independent_start === key ? null : body.independent_start,
    });
  const addScene = () => {
    const key = newKey("s", body.scenes);
    set({ scenes: [...body.scenes, { key, text: "", hint: "", choices: [] }], start: body.start ?? key });
  };
  const sceneOptions = body.scenes.map((x, i) => (
    <option key={x.key} value={x.key}>
      {t("scenarios.sceneN", { n: i + 1 })}
    </option>
  ));
  return (
    <form className="grid gap-5" onSubmit={submit}>
      <Panel title={t("scenarios.about")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField required maxLength={200} label={t("courses.name")} value={draft.title} {...written(language)} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
          <LanguageSelect label={t("courses.language")} value={language} onChange={(e) => setDraft({ ...draft, language: e.target.value })} />
        </div>
        <TextArea label={t("scenarios.situation")} maxLength={2000} value={body.situation} {...written(language)} onChange={(e) => set({ situation: e.target.value })} />
        <TextField
          type="number" min={0} max={100} required label={t("scenarios.passMark")} hint={t("scenarios.passHint")}
          value={body.pass_mark} onChange={(e) => set({ pass_mark: Number(e.target.value) })}
        />
      </Panel>
      <Panel title={t("scenarios.rules")}>
        <p className="max-w-prose">{t("scenarios.rulesHelp")}</p>
        {guides.error && <ErrorNotice error={guides.error} onRetry={() => void guides.refetch()} />}
        {guides.isPending && <Loading />}
        {guides.data?.length === 0 && <Notice>{t("scenarios.noGuides")}</Notice>}
        {body.rules.map((r, i) => {
          const name = t("scenarios.ruleN", { n: i + 1 });
          return (
            <section key={r.key} aria-label={name} className="grid gap-3 border-s-4 border-line ps-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3>{name}</h3>
                <RowTools name={name} first={i === 0} last={i === body.rules.length - 1} onMove={(by) => set({ rules: moved(body.rules, i, by) })} onRemove={() => removeRule(r.key)} />
              </div>
              <RuleRow rule={r} guides={guides.data ?? []} language={language} onChange={(c) => set({ rules: body.rules.map((x) => (x.key === r.key ? { ...x, ...c } : x)) })} />
            </section>
          );
        })}
        {body.rules.length < 12 && (
          <div>
            <Button onClick={() => set({ rules: [...body.rules, { key: newKey("r", body.rules), text: "", critical: false, guide_id: null, block_key: null }] })}>{t("scenarios.addRule")}</Button>
          </div>
        )}
      </Panel>
      {body.scenes.map((x, i) => {
        const name = t("scenarios.sceneN", { n: i + 1 });
        return (
          <Panel key={x.key}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2>{name}</h2>
              <RowTools name={name} first={i === 0} last={i === body.scenes.length - 1} onMove={(by) => set({ scenes: moved(body.scenes, i, by) })} onRemove={() => removeScene(x.key)} />
            </div>
            <SceneRow scene={x} body={body} name={name} language={language} onChange={(c) => set({ scenes: body.scenes.map((y) => (y.key === x.key ? { ...y, ...c } : y)) })} />
          </Panel>
        );
      })}
      <Panel title={t("scenarios.order")}>
        {body.scenes.length < 40 && (
          <div>
            <Button onClick={addScene}>{t("scenarios.addScene")}</Button>
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField label={t("scenarios.start")} value={body.start ?? ""} onChange={(e) => set({ start: e.target.value || null })}>
            <option value="">{t("intake.choose")}</option>
            {sceneOptions}
          </SelectField>
          <SelectField label={t("scenarios.startAlone")} hint={t("scenarios.startAloneHint")} value={body.independent_start ?? ""} onChange={(e) => set({ independent_start: e.target.value || null })}>
            <option value="">{t("scenarios.sameStart")}</option>
            {sceneOptions}
          </SelectField>
        </div>
      </Panel>
      <ErrorNotice error={save.error} />
      {save.isSuccess && !dirty && <Notice kind="done">{t("app.saved")}</Notice>}
      <div>
        <Button type="submit" kind="primary" busy={save.isPending}>
          {t("app.save")}
        </Button>
      </div>
    </form>
  );
}
