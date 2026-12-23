import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { RowTools } from "@/features/courses/parts";
import { newQuestion, QuestionEditor } from "@/features/courses/QuestionEditor";
import { useChange, useKeys } from "@/features/knowledge/data";
import { GuideText } from "@/features/knowledge/parts";
import { SourcePane, type Span } from "@/features/knowledge/SourcePane";
import { client, unwrap, type Schemas } from "@/lib/api";
import { BLOCK_TYPES, isBlockType, named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";

type Conversion = Schemas["ConversionOut"];
type Item = Schemas["ItemOut"];
type Kind = Item["kind"];
type Content = Schemas["ItemNew"]["content"];
const KINDS: Kind[] = ["objective", "gap", "module", "scene", "question"];

function Words({ item, language }: { item: Item; language: string }) {
  const { t } = useI18n();
  const c = item.content;
  const words = { lang: language, dir: direction(language) };
  if (c.question) {
    const q = c.question;
    return (
      <div {...words} className="grid gap-2">
        <p className="font-semibold">{q.prompt}</p>
        {q.kind === "number" ? (
          <p>
            <span lang="en">{t("banks.answer")}</span>: <bdi>{q.answer}</bdi>
          </p>
        ) : (
          <ul className="ms-5 list-disc">
            {q.choices?.map((x, i) => (
              <li key={i}>
                {x.text} {x.right && <Tag kind="good"><span lang="en">{t("banks.right")}</span></Tag>}
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  }
  const extra = [["visual", c.visual], ["narration", c.narration]] as const;
  return (
    <div className="grid gap-3">
      {c.text && (
        <p {...words} className="font-semibold">
          {c.text}
        </p>
      )}
      {(c.lines?.length ?? 0) > 0 && <GuideText lines={(c.lines ?? []).map((l, i) => ({ id: String(i), type: l.type, text: l.text }))} language={language} />}
      {extra.map(([name, text]) => text && (
        <div key={name}>
          <p className="text-sm font-semibold text-muted">{t(`scene.${name}`)}</p>
          <p {...words}>{text}</p>
        </div>
      ))}
    </div>
  );
}

function ItemDialog({ conversion, item, kind: fixed, moduleId, onClose }: { conversion: Conversion; item?: Item; kind?: Kind; moduleId?: string | null; onClose: () => void }) {
  const { t } = useI18n();
  const kind = item?.kind ?? fixed ?? "objective";
  const [content, setContent] = useState<Content>(() => item?.content ?? (kind === "question" ? { question: newQuestion() } : kind === "scene" ? { text: "", lines: [{ type: "step", text: "" }] } : { text: "" }));
  const save = useChange<unknown>(onClose);
  const words = { lang: conversion.language, dir: direction(conversion.language) };
  const lines = content.lines ?? [];
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (save.isPending) return;
    save.mutate(() =>
      item
        ? unwrap(client.PUT("/api/conversion-items/{item_id}", { params: { path: { item_id: item.id } }, body: { content, row_version: item.row_version } }))
        : unwrap(client.POST("/api/conversions/{conversion_id}/items", { params: { path: { conversion_id: conversion.id } }, body: { kind, module_id: moduleId ?? null, content } })),
    );
  };
  return (
    <Dialog wide={kind === "scene" || kind === "question"} title={t(item ? "bench.edit" : "bench.addNamed", { kind: t(`item.${kind}`) })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        {kind === "question" ? (
          <QuestionEditor question={content.question ?? newQuestion()} language={conversion.language} onChange={(question) => setContent({ ...content, question })} />
        ) : (
          <TextArea label={t(kind === "scene" || kind === "module" ? "docs.name" : "bench.text")} value={content.text ?? ""} required maxLength={1000} onChange={(e) => setContent({ ...content, text: e.target.value })} {...words} />
        )}
        {kind === "scene" && (
          <>
            <fieldset className="grid gap-3">
              <legend className="font-semibold">{t("bench.lines")}</legend>
              {lines.map((l, i) => {
                const set = (change: Partial<typeof l>) => setContent({ ...content, lines: lines.map((x, n) => (n === i ? { ...x, ...change } : x)) });
                const name = t("bench.line", { n: i + 1 });
                return (
                  <div key={i} className="grid items-end gap-3 sm:grid-cols-[10rem_1fr_auto]">
                    <SelectField label={t("bench.lineKind", { n: i + 1 })} value={l.type} onChange={(e) => isBlockType(e.target.value) && set({ type: e.target.value })}>
                      {BLOCK_TYPES.map((b) => (
                        <option key={b} value={b}>
                          {t(`block.${b}`)}
                        </option>
                      ))}
                    </SelectField>
                    <TextArea label={name} value={l.text} required maxLength={4000} onChange={(e) => set({ text: e.target.value })} {...words} />
                    <RowTools name={name} first last onRemove={() => setContent({ ...content, lines: lines.filter((_, n) => n !== i) })} />
                  </div>
                );
              })}
              <div>
                <Button disabled={lines.length >= 40} onClick={() => setContent({ ...content, lines: [...lines, { type: "note", text: "" }] })}>
                  {t("bench.addLine")}
                </Button>
              </div>
            </fieldset>
            <TextArea label={t("scene.visual")} value={content.visual ?? ""} maxLength={4000} onChange={(e) => setContent({ ...content, visual: e.target.value })} {...words} />
            <TextArea label={t("scene.narration")} value={content.narration ?? ""} maxLength={4000} onChange={(e) => setContent({ ...content, narration: e.target.value })} {...words} />
          </>
        )}
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(item ? "app.save" : "bench.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function ExportDialog({ conversion, onClose }: { conversion: Conversion; onClose: () => void }) {
  const { t } = useI18n();
  const { can } = useMe();
  const kinds = [...(can("course.manage") ? (["course"] as const) : []), ...(can("draft.edit") ? (["guide"] as const) : [])];
  const [kind, setKind] = useState<"course" | "guide">(kinds[0] ?? "course");
  const send = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const risk = (["LOW", "MEDIUM", "HIGH"] as const).find((r) => r === v["risk"]) ?? ("MEDIUM" as const);
    const body = { kind, code: v["code"] || null, title: v["title"] || null, risk, row_version: conversion.row_version };
    if (!send.isPending) send.mutate(() => unwrap(client.POST("/api/conversions/{conversion_id}/export", { params: { path: { conversion_id: conversion.id } }, body })));
  };
  return (
    <Dialog title={t("bench.export")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>{t("bench.exportHelp")}</p>
        <ErrorNotice error={send.error} />
        <SelectField label={t("bench.to")} value={kind} onChange={(e) => setKind(e.target.value === "guide" ? "guide" : "course")}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {t(`bench.to.${k}`)}
            </option>
          ))}
        </SelectField>
        {kind === "course" ? (
          <>
            <TextField name="title" label={t("courses.name")} defaultValue={conversion.title} required maxLength={200} />
            <TextField name="code" label={t("courses.code")} hint={t("courses.codeHint")} required maxLength={64} dir="ltr" />
          </>
        ) : (
          <SelectField name="risk" label={t("bench.risk")} defaultValue="MEDIUM">
            {(["LOW", "MEDIUM", "HIGH"] as const).map((r) => (
              <option key={r} value={r}>
                {t(`risk.${r}`)}
              </option>
            ))}
          </SelectField>
        )}
        <div>
          <Button type="submit" kind="primary" busy={send.isPending}>
            {t("bench.export")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Bench({ conversion }: { conversion: Conversion }) {
  const { t } = useI18n();
  const [near, setNear] = useState<Item | null>(null);
  const [citing, setCiting] = useState<Item | null>(null);
  const [open, setOpen] = useState<{ item: Item } | { kind: Kind; moduleId: string | null } | null>(null);
  const [left, setLeft] = useState(false);
  const change = useChange<unknown>();
  const editable = conversion.status === "ready";
  const items = conversion.entries;
  const modules = items.filter((x) => x.kind === "module");
  const loose = items.filter((x) => x.kind !== "module" && !x.module_id);
  const span: Span | null = near?.page != null && near.span_start != null && near.span_end != null ? { page: near.page, start: near.span_start, end: near.span_end } : null;

  const decide = (item: Item, state: "accepted" | "rejected") =>
    change.mutate(() => unwrap(client.PUT("/api/conversion-items/{item_id}/state", { params: { path: { item_id: item.id } }, body: { state, row_version: item.row_version } })));
  const cite = (item: Item, at: Span) => {
    setCiting(null);
    change.mutate(() => unwrap(client.PUT("/api/conversion-items/{item_id}", { params: { path: { item_id: item.id } }, body: { content: item.content, cite: at, row_version: item.row_version } })));
  };

  const card = (item: Item) => {
    if (left && item.state !== "proposed") return null;
    const name = (item.content.text ?? item.content.question?.prompt ?? "").slice(0, 80);
    return (
      // The document beside it follows to the passage of the item in use.
      // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
      <li
        key={item.id}
        onFocus={() => setNear(item)}
        className={`grid gap-3 rounded-md border bg-surface p-4 ${near?.id === item.id ? "border-accent" : "border-line"} ${item.state === "rejected" ? "border-dashed" : ""}`}
      >
        <p className="flex flex-wrap gap-2">
          <Tag kind="strong">{t(`item.${item.kind}`)}</Tag>
          <Tag kind={item.state === "accepted" ? "good" : item.state === "rejected" ? "bad" : "plain"}>{named(t, "itemState", item.state)}</Tag>
          <Tag>{named(t, "itemOrigin", item.origin)}</Tag>
        </p>
        <Words item={item} language={conversion.language} />
        {item.excerpt ? (
          <p className="text-sm">
            <span className="text-muted">{t("bench.from", { page: item.page ?? 0 })}</span>{" "}
            <q lang={conversion.language} dir={direction(conversion.language)}>
              {item.excerpt.length > 240 ? `${item.excerpt.slice(0, 240)}…` : item.excerpt}
            </q>
          </p>
        ) : (
          <p className="font-semibold text-danger">{t("bench.noCitation")}</p>
        )}
        {item.decided_by && <p className="text-sm text-muted">{t("bench.decidedBy", { by: item.decided_by })}</p>}
        {editable && (
          <div className="flex flex-wrap gap-2">
            {item.state !== "accepted" && (
              <Button kind="primary" disabled={!item.excerpt} aria-label={t("bench.acceptNamed", { name })} onClick={() => decide(item, "accepted")}>
                {t("bench.accept")}
              </Button>
            )}
            {item.state !== "rejected" && (
              <Button aria-label={t("bench.rejectNamed", { name })} onClick={() => decide(item, "rejected")}>
                {t("bench.reject")}
              </Button>
            )}
            <Button aria-label={t("bench.editNamed", { name })} onClick={() => setOpen({ item })}>
              {t("bench.edit")}
            </Button>
            <Button aria-label={t("bench.citeNamed", { name })} onClick={() => setCiting(item)}>
              {t("bench.cite")}
            </Button>
          </div>
        )}
      </li>
    );
  };
  const adders = (moduleId: string | null, kinds: Kind[]) =>
    editable && (
      <div className="flex flex-wrap gap-2">
        {kinds.map((k) => (
          <Button key={k} onClick={() => setOpen({ kind: k, moduleId })}>
            {t("bench.addNamed", { kind: t(`item.${k}`) })}
          </Button>
        ))}
      </div>
    );
  return (
    <div className="reviewer grid items-start gap-4 lg:grid-cols-2">
      <SourcePane
        key={citing?.id ?? "read"}
        sourceId={conversion.source_id}
        label={conversion.title}
        language={conversion.language}
        span={span}
        picking={citing ? { number: items.indexOf(citing) + 1, onUse: (at) => cite(citing, at), onCancel: () => setCiting(null) } : undefined}
      />
      <div className="grid min-w-0 gap-5">
        <ErrorNotice error={change.error} />
        <p className="flex flex-wrap items-center gap-3">
          <span role="status">{t("bench.undecided", { n: conversion.undecided, all: conversion.items })}</span>
          <Button aria-pressed={left} onClick={() => setLeft(!left)}>
            {t(left ? "bench.showAll" : "bench.showLeft")}
          </Button>
        </p>
        <section aria-labelledby="bench-general" className="grid gap-3">
          <h2 id="bench-general">{t("bench.general")}</h2>
          <ul className="grid gap-3">{loose.map(card)}</ul>
          {adders(null, KINDS.filter((k) => k === "objective" || k === "gap" || k === "module"))}
        </section>
        {modules.map((m) => {
          const own = items.filter((x) => x.module_id === m.id);
          const open = [m, ...own].filter((x) => x.state === "proposed" && x.excerpt).length;
          return (
            <section key={m.id} aria-labelledby={`module-${m.id}`} className="grid gap-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 id={`module-${m.id}`} lang={conversion.language}>
                  {m.content.text}
                </h2>
                {editable && open > 0 && (
                  <Button
                    busy={change.isPending}
                    aria-label={t("bench.acceptModule", { n: open, name: m.content.text ?? "" })}
                    onClick={() => change.mutate(() => unwrap(client.POST("/api/conversions/{conversion_id}/accept", { params: { path: { conversion_id: conversion.id } }, body: { module_id: m.id } })))}
                  >
                    {t("bench.acceptAll", { n: open })}
                  </Button>
                )}
              </div>
              <ul className="grid gap-3">
                {card(m)}
                {own.map(card)}
              </ul>
              {adders(m.id, KINDS.filter((k) => k !== "module"))}
            </section>
          );
        })}
      </div>
      {open && ("item" in open ? <ItemDialog conversion={conversion} item={open.item} onClose={() => setOpen(null)} /> : <ItemDialog conversion={conversion} kind={open.kind} moduleId={open.moduleId} onClose={() => setOpen(null)} />)}
    </div>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { conversionId = "" } = useParams();
  const key = useKeys();
  const [exporting, setExporting] = useState(false);
  const found = useQuery({
    queryKey: key("conversions", conversionId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/conversions/{conversion_id}", { params: { path: { conversion_id: conversionId } }, signal })),
    refetchInterval: (q) => (q.state.data?.status === "queued" ? 2000 : false),
  });
  const c = found.data;
  if (!c) {
    return (
      <Page title={t("nav.workbench")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  return (
    <Page
      title={c.title}
      actions={
        c.status === "ready" &&
        (can("course.manage") || can("draft.edit")) && (
          <Button kind="primary" disabled={c.undecided > 0} onClick={() => setExporting(true)}>
            {t("bench.export")}
          </Button>
        )
      }
    >
      <p className="flex flex-wrap gap-4">
        <Link to="/workbench">{t("nav.workbench")}</Link>
        <Tag kind="strong">{named(t, "conversion", c.status)}</Tag>
        {c.model && <span className="text-muted">{c.model}</span>}
      </p>
      {c.status === "queued" && <Notice>{t("bench.working")}</Notice>}
      {c.status === "failed" && <Notice kind="error">{t("bench.failed", { reason: named(t, "note", c.reason ?? "") })}</Notice>}
      {c.exported.length > 0 && (
        <Panel title={t("bench.exported")}>
          <p>{t("bench.exportedHelp")}</p>
          <ul className="ms-5 list-disc">
            {c.exported.map((x) => (
              <li key={x.id}>
                <Link to={x.kind === "course" ? `/courses/${x.id}` : `/versions/${x.id}`}>{x.title}</Link>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {c.warnings.length > 0 && (
        <details>
          <summary className="min-h-11 cursor-pointer py-2 font-semibold">{t("bench.warnings", { n: c.warnings.length })}</summary>
          <ul className="ms-5 list-disc">
            {c.warnings.map((w, i) => (
              <li key={i}>
                {named(t, "note", typeof w["kind"] === "string" ? w["kind"] : "")}
                {typeof w["text"] === "string" && w["text"] && `: ${w["text"]}`}
              </li>
            ))}
          </ul>
        </details>
      )}
      {c.status !== "queued" && c.status !== "failed" && <Bench conversion={c} />}
      {exporting && <ExportDialog conversion={c} onClose={() => setExporting(false)} />}
    </Page>
  );
}
