import { Button, Check, SelectField, TextArea, TextField } from "@/design/ui";
import { direction, useI18n } from "@/lib/i18n";
import type { Question } from "./data";
import { RowTools } from "./parts";

export const newQuestion = (): Question => ({
  kind: "single",
  prompt: "",
  choices: [
    { text: "", right: true },
    { text: "", right: false },
  ],
  explanation: "",
  points: 1,
});

const KINDS = ["single", "multiple", "number"] as const;

export function QuestionEditor<Q extends Question>({ question, language, onChange }: { question: Q; language: string; onChange: (question: Q) => void }) {
  const { t } = useI18n();
  const set = (part: Partial<Question>) => onChange({ ...question, ...part });
  const choices = question.choices ?? [];
  const words = { lang: language, dir: direction(language) };
  const setKind = (kind: Question["kind"]) => {
    if (kind === "number") {
      set({ kind, choices: [], answer: question.answer ?? 0 });
      return;
    }
    const base = choices.length ? choices : (newQuestion().choices ?? []);
    const first = Math.max(0, base.findIndex((c) => c.right));
    set({ kind, answer: null, choices: kind === "single" ? base.map((c, i) => ({ ...c, right: i === first })) : base });
  };
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
        <SelectField label={t("banks.kind")} value={question.kind} onChange={(e) => setKind(KINDS.find((k) => k === e.target.value) ?? "single")}>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {t(`banks.${k}`)}
            </option>
          ))}
        </SelectField>
        <TextField type="number" min={1} max={100} label={t("banks.points")} value={question.points ?? 1} onChange={(e) => set({ points: Number(e.target.value) })} />
      </div>
      <TextArea required maxLength={2000} label={t("banks.prompt")} value={question.prompt} onChange={(e) => set({ prompt: e.target.value })} {...words} />
      {question.kind === "number" ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField type="number" step="any" required label={t("banks.answer")} value={question.answer ?? ""} onChange={(e) => set({ answer: e.target.value === "" ? null : Number(e.target.value) })} />
          <TextField type="number" step="any" min={0} label={t("banks.tolerance")} hint={t("banks.toleranceHint")} value={question.tolerance ?? 0} onChange={(e) => set({ tolerance: Number(e.target.value) })} />
        </div>
      ) : (
        <fieldset className="grid gap-3">
          <legend className="font-semibold">{t("banks.choices")}</legend>
          {choices.map((c, i) => {
            const edit = (part: Partial<typeof c>) => set({ choices: choices.map((x, j) => (i === j ? { ...x, ...part } : question.kind === "single" && part.right ? { ...x, right: false } : x)) });
            const name = t("banks.choice", { n: i + 1 });
            return (
              <div key={i} className="flex flex-wrap items-end gap-3">
                <div className="min-w-52 grow">
                  <TextField required maxLength={500} label={name} value={c.text} onChange={(e) => edit({ text: e.target.value })} {...words} />
                </div>
                <Check label={t("banks.right")} aria-label={t("banks.rightOf", { name })} checked={c.right ?? false} onChange={(e) => edit({ right: e.target.checked })} />
                {choices.length > 2 && <RowTools name={name} first last onRemove={() => set({ choices: choices.filter((_, j) => j !== i) })} />}
              </div>
            );
          })}
          {choices.length < 10 && (
            <div>
              <Button onClick={() => set({ choices: [...choices, { text: "", right: false }] })}>{t("banks.addChoice")}</Button>
            </div>
          )}
        </fieldset>
      )}
      <TextArea maxLength={2000} label={t("banks.explanation")} value={question.explanation ?? ""} onChange={(e) => set({ explanation: e.target.value })} {...words} />
    </div>
  );
}
