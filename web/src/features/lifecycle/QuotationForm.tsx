import { useState, type SubmitEvent } from "react";
import { Button, Dialog, ErrorNotice, TextArea, TextField } from "@/design/ui";
import type { Schemas } from "@/lib/api";
import { money, paise } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Quotation } from "./data";

type Line = { key: string; text: string; quantity: string; unit: string; price: string };
type Step = { key: string; title: string; percent: string };

const line = (more: Partial<Line> = {}): Line => ({ key: crypto.randomUUID(), text: "", quantity: "1", unit: "piece", price: "", ...more });
const step = (more: Partial<Step> = {}): Step => ({ key: crypto.randomUUID(), title: "", percent: "", ...more });
const inDays = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString().slice(0, 10);
const change = <T extends { key: string }>(rows: T[], key: string, to: Partial<T>) => rows.map((x) => (x.key === key ? { ...x, ...to } : x));

/** ``busy`` and ``error`` belong to the change that the caller makes with the values. */
export function QuotationForm({ quote, busy, error, onSave, onClose }: {
  quote?: Quotation;
  busy: boolean;
  error: unknown;
  onSave: (body: Schemas["QuotationIn"]) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const [lines, setLines] = useState(() => quote?.lines.map((x) => line({ ...x, price: String(x.price / 100) })) ?? [line()]);
  const [steps, setSteps] = useState(() => quote?.milestones.map((x) => step({ title: x.title, percent: String(x.percent) })) ?? [step()]);
  const total = lines.reduce((sum, x) => sum + Math.round(Number(x.quantity) * paise(x.price)), 0);
  const percent = steps.reduce((sum, x) => sum + Number(x.percent), 0);
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    onSave({
      title: v["title"] ?? "",
      scope: v["scope"] ?? "",
      lines: lines.map((x) => ({ text: x.text, quantity: x.quantity, unit: x.unit, price: paise(x.price) })),
      milestones: steps.map((x) => ({ title: x.title, percent: Number(x.percent) })),
      payment_days: Number(v["payment"]),
      valid_until: v["valid"] ?? "",
      warranty_days: Number(v["warranty"]),
      amc_rate: v["amc"] ? Math.round(Number(v["amc"]) * 100) : null,
      amc_hours: Number(v["hours"] ?? 0),
    });
  };
  return (
    <Dialog wide title={quote ? t("quote.edit") : t("quote.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <TextField name="title" label={t("quote.title")} defaultValue={quote?.title} maxLength={200} required />
        <TextArea name="scope" label={t("quote.scope")} defaultValue={quote?.scope} rows={4} required />
        <fieldset className="grid gap-3">
          <legend className="mb-2 font-semibold">{t("quote.lines")}</legend>
          {lines.map((x, i) => (
            <div key={x.key} className="grid gap-3 border-t border-line pt-3 sm:grid-cols-[1fr_7rem_7rem_9rem_auto] sm:items-end">
              <TextField label={t("quote.lineText", { n: i + 1 })} value={x.text} maxLength={200} required onChange={(e) => setLines(change(lines, x.key, { text: e.target.value }))} />
              <TextField type="number" min="0.01" max="1000000" step="0.01" label={t("quote.quantityOf", { n: i + 1 })} value={x.quantity} required onChange={(e) => setLines(change(lines, x.key, { quantity: e.target.value }))} />
              <TextField label={t("quote.unitOf", { n: i + 1 })} value={x.unit} maxLength={20} required onChange={(e) => setLines(change(lines, x.key, { unit: e.target.value }))} />
              <TextField type="number" min="0" step="0.01" label={t("quote.priceOf", { n: i + 1 })} value={x.price} required onChange={(e) => setLines(change(lines, x.key, { price: e.target.value }))} />
              {lines.length > 1 && (
                <Button aria-label={t("quote.removeLine", { n: i + 1 })} onClick={() => setLines(lines.filter((y) => y !== x))}>
                  {t("quote.remove")}
                </Button>
              )}
            </div>
          ))}
          <div>
            <Button onClick={() => setLines([...lines, line()])}>{t("quote.addLine")}</Button>
          </div>
        </fieldset>
        <fieldset className="grid gap-3">
          <legend className="mb-2 font-semibold">{t("quote.steps")}</legend>
          {steps.map((x, i) => (
            <div key={x.key} className="grid gap-3 border-t border-line pt-3 sm:grid-cols-[1fr_10rem_auto] sm:items-end">
              <TextField label={t("quote.stepTitle", { n: i + 1 })} value={x.title} maxLength={200} required onChange={(e) => setSteps(change(steps, x.key, { title: e.target.value }))} />
              <TextField type="number" min="1" max="100" label={t("quote.percentOf", { n: i + 1 })} value={x.percent} required onChange={(e) => setSteps(change(steps, x.key, { percent: e.target.value }))} />
              {steps.length > 1 && (
                <Button aria-label={t("quote.removeStep", { n: i + 1 })} onClick={() => setSteps(steps.filter((y) => y !== x))}>
                  {t("quote.remove")}
                </Button>
              )}
            </div>
          ))}
          <div>
            <Button onClick={() => setSteps([...steps, step()])}>{t("quote.addStep")}</Button>
          </div>
        </fieldset>
        <p role="status" className="font-semibold">
          {t("quote.soFar", { total: money(total), percent })}
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField name="valid" type="date" label={t("quote.validUntil")} defaultValue={quote?.valid_until ?? inDays(30)} required />
          <TextField name="payment" type="number" min="0" max="180" label={t("quote.paymentDays")} defaultValue={quote?.payment_days} required />
          <TextField name="warranty" type="number" min="0" max="3650" label={t("quote.warranty")} defaultValue={quote?.warranty_days} required />
          <TextField name="amc" type="number" min="0" max="100" step="0.01" label={t("quote.amc")} hint={t("quote.amcHint")} defaultValue={quote?.amc_rate == null ? "" : quote.amc_rate / 100} />
          <TextField name="hours" type="number" min="0" max="2000" label={t("quote.amcHours")} hint={t("quote.amcHoursHelp")} defaultValue={quote?.amc_hours ?? 0} required />
        </div>
        <ErrorNotice error={error} />
        <div>
          <Button type="submit" kind="primary" busy={busy}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
