import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Button, Check, ErrorNotice, Loading, Notice, Page, SelectField, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { CONTENT_LANGUAGES, named } from "@/lib/content";
import { day } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { DAYS, daysOf, KINDS, useFormats } from "./data";

type Brief = Schemas["BriefOut"];
type Answers = Required<Brief["answers"]>;

/** The service always sends every answer. The generated type cannot say so, because the form may leave some out. */
const filled = (a: Brief["answers"]): Answers => ({
  title: "", goal: "", audience: "", devices: [], languages: [], format: null, tool: null, deliverables: [], launch_on: null, timezone: null,
  workdays: [], day_starts: "09:00", day_ends: "18:00", holidays: [], ...a,
});
type Format = Schemas["FormatOut"];

const STEPS = ["need", "people", "product", "plan", "check"] as const;
type Step = (typeof STEPS)[number];
/** Where each missing answer is asked. */
const ASKED: Record<string, Step> = {
  title: "need", goal: "need", audience: "people", devices: "people", languages: "people", format: "product", tool: "product",
  deliverables: "product", timezone: "plan", workdays: "plan", day_ends: "plan",
};
const DEVICES = ["phone", "tablet", "laptop", "kiosk", "classroom"] as const;

function Boxes<V extends string | number>({ label, options, chosen, name, onChange }: {
  label: string;
  options: readonly V[];
  chosen: V[];
  name: (value: V) => string;
  onChange: (values: V[]) => void;
}) {
  return (
    <fieldset>
      <legend className="font-semibold">{label}</legend>
      <div className="flex flex-wrap gap-x-6">
        {options.map((v) => (
          <Check
            key={v}
            label={name(v)}
            checked={chosen.includes(v)}
            onChange={() => onChange(chosen.includes(v) ? chosen.filter((x) => x !== v) : options.filter((x) => x === v || chosen.includes(x)))}
          />
        ))}
      </div>
    </fieldset>
  );
}

function Product({ a, set, formats }: { a: Answers; set: (change: Partial<Answers>) => void; formats: Format[] }) {
  const { t } = useI18n();
  const format = formats.find((f) => f.code === a.format);
  const items = a.deliverables;
  return (
    <>
      <SelectField
        label={t("intake.format")}
        value={a.format ?? ""}
        onChange={(e) => {
          const next = formats.find((f) => f.code === e.target.value);
          // A tool that cannot make the new format would stop the project later.
          const tool = next?.tools.includes(a.tool ?? "") ? a.tool : null;
          set({ format: (next?.code ?? null) as Answers["format"], tool });
        }}
      >
        <option value="">{t("intake.choose")}</option>
        {formats.map((f) => (
          <option key={f.code} value={f.code}>
            {named(t, "format", f.code)}
          </option>
        ))}
      </SelectField>
      {format && (
        <>
          <SelectField label={t("intake.tool")} value={a.tool ?? ""} onChange={(e) => set({ tool: (e.target.value || null) as Answers["tool"] })}>
            <option value="">{t("intake.choose")}</option>
            {format.tools.map((x) => (
              <option key={x} value={x}>
                {named(t, "tool", x)}
              </option>
            ))}
          </SelectField>
          <p>
            <span className="font-semibold">{t("intake.stages")}</span> {format.stages.join(", ")}.{" "}
            {t("intake.takes", { n: format.working_days })}
          </p>
        </>
      )}
      <fieldset className="grid gap-3">
        <legend className="mb-1 font-semibold">{t("intake.deliverables")}</legend>
        {items.map((x, i) => (
          <div key={i} className="grid items-end gap-3 sm:grid-cols-[1fr_12rem_auto]">
            <TextField
              label={t("intake.deliverable", { n: i + 1 })}
              value={x.title}
              maxLength={200}
              onChange={(e) => set({ deliverables: items.map((o, n) => (n === i ? { ...o, title: e.target.value } : o)) })}
            />
            <SelectField
              label={t("intake.kindOf", { n: i + 1 })}
              value={x.kind ?? format?.kind ?? ""}
              onChange={(e) => set({ deliverables: items.map((o, n) => (n === i ? { ...o, kind: KINDS.find((k) => k === e.target.value) ?? null } : o)) })}
            >
              {!x.kind && !format && <option value="">{t("intake.asFormat")}</option>}
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`deliverable.${k}`)}
                </option>
              ))}
            </SelectField>
            <Button aria-label={t("courses.remove", { name: x.title || String(i + 1) })} onClick={() => set({ deliverables: items.filter((_, n) => n !== i) })}>
              {t("assets.remove")}
            </Button>
          </div>
        ))}
        <div>
          <Button disabled={items.length >= 50} onClick={() => set({ deliverables: [...items, { title: "", kind: null }] })}>
            {t("intake.addDeliverable")}
          </Button>
        </div>
      </fieldset>
    </>
  );
}

/** The part of the form that says when work can happen. Also used on a running project. */
export function Calendar({ value, onChange }: {
  value: Pick<Answers, "timezone" | "workdays" | "day_starts" | "day_ends" | "holidays">;
  onChange: (change: Partial<Pick<Answers, "timezone" | "workdays" | "day_starts" | "day_ends" | "holidays">>) => void;
}) {
  const { t } = useI18n();
  const [holidays, setHolidays] = useState(value.holidays.join("\n"));
  const zones = Intl.supportedValuesOf("timeZone");
  const zone = value.timezone ?? "";
  return (
    <>
      <SelectField label={t("intake.timezone")} value={zone} onChange={(e) => onChange({ timezone: e.target.value || null })}>
        <option value="">{t("intake.choose")}</option>
        {(zone && !zones.includes(zone) ? [zone, ...zones] : zones).map((z) => (
          <option key={z}>{z}</option>
        ))}
      </SelectField>
      <Boxes label={t("intake.workdays")} options={DAYS} chosen={value.workdays} name={(d) => named(t, "weekday", String(d))} onChange={(workdays) => onChange({ workdays })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField type="time" label={t("intake.dayStarts")} value={value.day_starts.slice(0, 5)} onChange={(e) => onChange({ day_starts: e.target.value || "09:00" })} />
        <TextField type="time" label={t("intake.dayEnds")} value={value.day_ends.slice(0, 5)} onChange={(e) => onChange({ day_ends: e.target.value || "18:00" })} />
      </div>
      <TextArea
        label={t("intake.holidays")}
        hint={t("intake.holidaysHint")}
        value={holidays}
        dir="ltr"
        onChange={(e) => {
          setHolidays(e.target.value);
          onChange({ holidays: daysOf(e.target.value).filter((d) => /^\d{4}-\d\d-\d\d$/.test(d) && !Number.isNaN(Date.parse(d))) });
        }}
      />
      <p className="text-sm text-muted">{t("intake.holidaysRead", { n: value.holidays.length })}</p>
    </>
  );
}

function Summary({ brief, onOpen }: { brief: Brief; onOpen: (step: Step) => void }) {
  const { t } = useI18n();
  const a = filled(brief.answers);
  if (brief.missing.length) {
    return (
      <Notice kind="error">
        <p>{t("intake.missing")}</p>
        <ul className="mt-2 flex flex-wrap gap-2">
          {brief.missing.map((name) => (
            <li key={name}>
              <Button onClick={() => onOpen(ASKED[name] ?? "need")}>{named(t, "intake.need", name)}</Button>
            </li>
          ))}
        </ul>
      </Notice>
    );
  }
  const facts: [string, string][] = [
    [t("intake.title"), a.title],
    [t("intake.goal"), a.goal],
    [t("intake.audience"), a.audience],
    [t("intake.languages"), a.languages.map((l) => CONTENT_LANGUAGES[l] ?? l).join(", ")],
    [t("intake.format"), named(t, "format", a.format ?? "")],
    [t("intake.tool"), named(t, "tool", a.tool ?? "")],
    [t("intake.deliverables"), a.deliverables.map((x) => x.title).join(", ")],
    [t("intake.launch"), a.launch_on ? day(a.launch_on, "en") : t("projects.noLaunch")],
    [t("intake.plan"), t("intake.takes", { n: brief.working_days ?? 0 })],
  ];
  return (
    <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[12rem_1fr]">
      {facts.map(([name, text]) => (
        <div key={name} className="contents">
          <dt className="text-muted">{name}</dt>
          <dd className="mb-2 sm:mb-0">{text}</dd>
        </div>
      ))}
    </dl>
  );
}

function Wizard({ brief, formats }: { brief: Brief; formats: Format[] }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [answers, setAnswers] = useState(() => filled(brief.answers));
  const [changed, setChanged] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const save = useChange<Brief>(() => setChanged(false));
  const create = useChange<Schemas["Made"]>((made) => void navigate(`/projects/${made.id}`, { replace: true }));
  const at = Math.max(0, STEPS.findIndex((x) => x === params.get("step")));
  const step = STEPS[at] ?? "need";
  const set = (change: Partial<Answers>) => {
    setChanged(true);
    setAnswers((now) => ({ ...now, ...change }));
  };
  const store = () =>
    unwrap(
      client.PUT("/api/briefs/{brief_id}", {
        params: { path: { brief_id: brief.id } },
        body: { answers: { ...answers, deliverables: answers.deliverables.filter((x) => x.title.trim()) }, row_version: brief.row_version },
      }),
    );
  /** Every step saves, so closing the tab loses at most the page in view. */
  const go = (next: Step) => {
    const move = () => {
      setParams({ step: next });
      heading.current?.focus();
    };
    if (changed) save.mutate(store, { onSuccess: move });
    else move();
  };
  return (
    <Page title={answers.title || t("projects.new")}>
      <ol className="flex flex-wrap gap-2" aria-label={t("intake.steps")}>
        {STEPS.map((x, i) => (
          <li key={x}>
            <Button aria-current={x === step ? "step" : undefined} className={x === step ? "border-2 border-accent" : ""} onClick={() => go(x)}>
              <bdi>{i + 1}</bdi> {t(`intake.step.${x}`)}
            </Button>
          </li>
        ))}
      </ol>
      <ErrorNotice error={save.error ?? create.error} />
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          go(STEPS[at + 1] ?? "check");
        }}
      >
        <section className="grid gap-4 rounded-lg border border-line bg-surface p-4 sm:p-5">
          <h2 ref={heading} tabIndex={-1} className="outline-none">
            {t(`intake.step.${step}`)}
          </h2>
          {step === "need" && (
            <>
              <TextField label={t("intake.title")} value={answers.title} maxLength={200} onChange={(e) => set({ title: e.target.value })} />
              <TextArea label={t("intake.goal")} hint={t("intake.goalHint")} value={answers.goal} maxLength={2000} onChange={(e) => set({ goal: e.target.value })} />
            </>
          )}
          {step === "people" && (
            <>
              <TextArea label={t("intake.audience")} hint={t("intake.audienceHint")} value={answers.audience} maxLength={1000} onChange={(e) => set({ audience: e.target.value })} />
              <Boxes label={t("intake.devices")} options={DEVICES} chosen={answers.devices} name={(d) => t(`device.${d}`)} onChange={(devices) => set({ devices })} />
              <Boxes label={t("intake.languages")} options={Object.keys(CONTENT_LANGUAGES)} chosen={answers.languages} name={(l) => CONTENT_LANGUAGES[l] ?? l} onChange={(languages) => set({ languages })} />
            </>
          )}
          {step === "product" && <Product a={answers} set={set} formats={formats} />}
          {step === "plan" && (
            <>
              <TextField type="date" label={t("intake.launch")} value={answers.launch_on ?? ""} onChange={(e) => set({ launch_on: e.target.value || null })} />
              <Calendar value={answers} onChange={set} />
            </>
          )}
          {step === "check" && <Summary brief={brief} onOpen={go} />}
        </section>
        <div className="flex flex-wrap items-center gap-3">
          {step !== "check" && (
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("intake.next")}
            </Button>
          )}
          {step === "check" && !brief.missing.length && (
            <Button
              kind="primary"
              busy={create.isPending}
              onClick={() =>
                create.mutate(() =>
                  unwrap(
                    client.POST("/api/briefs/{brief_id}/project", {
                      params: { path: { brief_id: brief.id }, query: { row_version: brief.row_version } },
                    }),
                  ),
                )
              }
            >
              {t("intake.create")}
            </Button>
          )}
          <p role="status" className="text-muted">
            {save.isPending ? t("intake.saving") : changed ? t("intake.unsaved") : t("intake.saved")}
          </p>
        </div>
      </form>
    </Page>
  );
}

export function Component() {
  const { t } = useI18n();
  const { briefId = "" } = useParams();
  const key = useKeys();
  const brief = useQuery({
    queryKey: key("briefs", briefId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/briefs/{brief_id}", { params: { path: { brief_id: briefId } }, signal })),
  });
  const formats = useFormats();
  if (brief.data && formats.data) return <Wizard brief={brief.data} formats={formats.data} />;
  return (
    <Page title={t("projects.new")}>
      <ErrorNotice error={brief.error ?? formats.error} onRetry={() => void Promise.all([brief.refetch(), formats.refetch()])} />
      {!brief.error && !formats.error && <Loading />}
    </Page>
  );
}
