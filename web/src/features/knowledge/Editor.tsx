import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router";
import { Button, Dialog, ErrorNotice, Notice, SelectField, TextArea, TextField } from "@/design/ui";
import { ApiError, client, unwrap } from "@/lib/api";
import { BLOCK_TYPES, isBlockType, named, type Version } from "@/lib/content";
import { bodyOf, draftOf, merge, same, TAGS, type Choices, type Draft, type EditBlock, type Field } from "@/lib/draft";
import { direction, useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { useStep } from "./data";
import { BlockFacts } from "./BlockFacts";
import { SourcePane, type Span } from "./SourcePane";

/** Both edits side by side. The person chooses; nothing is thrown away before that. */
function ConflictDialog({
  base,
  mine,
  theirs,
  onUse,
  onClose,
}: {
  base: Draft;
  mine: Draft;
  theirs: Draft;
  onUse: (merged: Draft) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const [choices, setChoices] = useState<Choices>({});
  const { draft, conflicts } = merge(base, mine, theirs, choices);
  const nameOf = (id: string) => {
    if (id === "order") return t("conflict.order");
    if (id in base.fields) return fieldName(id as Field, t);
    const at = draft.blocks.findIndex((b) => b.key === id);
    return at < 0 ? t("version.blocks") : t("version.number", { number: at + 1 });
  };
  return (
    <Dialog wide title={t("conflict.title")} onClose={onClose}>
      <div className="grid gap-4">
        <p>{t(conflicts.length > 0 ? "conflict.help" : "conflict.clean")}</p>
        {conflicts.map((c) => (
          <fieldset key={c.id} className="grid gap-2 sm:grid-cols-2">
            <legend className="font-semibold">{nameOf(c.id)}</legend>
            {(["mine", "theirs"] as const).map((side) => (
              <label key={side} className="grid min-h-11 grid-cols-[auto_1fr] gap-x-3 rounded-md border border-control p-3">
                <input
                  type="radio"
                  name={c.id}
                  className="mt-0.5 size-5 accent-brand"
                  checked={choices[c.id] === side}
                  onChange={() => setChoices({ ...choices, [c.id]: side })}
                />
                <strong>{t(`conflict.${side}`)}</strong>
                <span dir="auto" className="col-start-2 wrap-anywhere">
                  {c[side] ?? t("conflict.removed")}
                </span>
              </label>
            ))}
          </fieldset>
        ))}
        <div>
          <Button kind="primary" disabled={conflicts.some((c) => !choices[c.id])} onClick={() => onUse(draft)}>
            {t("conflict.use")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function fieldName(field: Field, t: (key: Key) => string): string {
  if (field === "title") return t("version.name");
  if (field === "escalation_route") return t("version.escalation");
  return t(`version.${field}`);
}

let made = 0;

/**
 * The draft beside its source. Focus moves through the blocks with the Tab key, the passage of the
 * focused block is marked in the source, and every change can be made with buttons.
 */
export function Editor({ version, onDirty }: { version: Version; onDirty: (dirty: boolean) => void }) {
  const { t } = useI18n();
  // The version this person started from. It changes only when they save or accept a merge.
  const [start, setStart] = useState(version);
  const [draft, setDraft] = useState(() => draftOf(version));
  const [active, setActive] = useState<string | null>(null);
  const [citing, setCiting] = useState<string | null>(null);
  const [conflict, setConflict] = useState<Version | null>(null);
  const [saved, setSaved] = useState(false);
  const focusNext = useRef<string | null>(null);
  const list = useRef<HTMLOListElement>(null);
  const base = draftOf(start);
  const dirty = !same(base, draft);

  const step = useStep<Version>("version", version.id, (now) => {
    setStart(now);
    setDraft(draftOf(now));
    setSaved(true);
  });
  // Another action on this page, such as a new risk, also moves the version on.
  if (!dirty && version.row_version > start.row_version) {
    setStart(version);
    setDraft(draftOf(version));
  }

  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [dirty]);
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (confirm(t("version.leave"))) blocker.proceed();
    else blocker.reset();
  }, [blocker, t]);
  // Moving a block must not lose the keyboard: focus follows it.
  useEffect(() => {
    if (!focusNext.current) return;
    list.current?.querySelector<HTMLElement>(focusNext.current)?.focus();
    focusNext.current = null;
  });

  const params = { path: { version_id: version.id } };
  const save = (what: Draft, row_version: number) =>
    step.mutate(() => unwrap(client.PUT("/api/versions/{version_id}", { params, body: bodyOf(what, row_version) })), {
      onError: (error) => {
        if (!(error instanceof ApiError) || error.code !== "stale") return;
        void unwrap(client.GET("/api/versions/{version_id}", { params })).then(setConflict);
      },
    });

  const change = (blocks: EditBlock[]) => {
    setSaved(false);
    setDraft((d) => ({ ...d, blocks }));
  };
  const edit = (key: string, part: Partial<EditBlock>) => change(draft.blocks.map((b) => (b.key === key ? { ...b, ...part } : b)));
  const setField = (name: Field, value: string) => {
    setSaved(false);
    setDraft((d) => ({ ...d, fields: { ...d.fields, [name]: value } }));
  };
  const move = (at: number, by: 1 | -1) => {
    const blocks = [...draft.blocks];
    const [block] = blocks.splice(at, 1);
    if (!block) return;
    blocks.splice(at + by, 0, block);
    const end = at + by === 0 || at + by === draft.blocks.length - 1;
    const button = end ? (by === 1 ? "up" : "down") : by === 1 ? "down" : "up";
    focusNext.current = `[data-block="${block.key}"] [data-move="${button}"]`;
    change(blocks);
  };
  const remove = (at: number) => {
    const next = draft.blocks[at + 1] ?? draft.blocks[at - 1];
    if (next) focusNext.current = `[data-block="${next.key}"] textarea`;
    change(draft.blocks.filter((_, i) => i !== at));
  };
  const add = () => {
    const key = `new-${++made}`;
    focusNext.current = `[data-block="${key}"] textarea`;
    change([...draft.blocks, { key, type: "step", text: "", uncited_reason: "" }]);
  };

  const spanOf = (key: string | null): Span | null => {
    const own = draft.blocks.find((b) => b.key === key)?.cite;
    if (own) return own;
    const b = start.blocks.find((x) => x.key === key);
    return b?.page != null && b.span_start != null && b.span_end != null ? { page: b.page, start: b.span_start, end: b.span_end } : null;
  };
  const problemOf = (key: string) => start.problems.find((p) => p.block_key === key);
  const citingAt = draft.blocks.findIndex((b) => b.key === citing);

  return (
    <div className="reviewer grid items-start gap-4 lg:grid-cols-2">
      {version.source_id && (
        <SourcePane
          key={citing}
          sourceId={version.source_id}
          label={version.source_label ?? ""}
          language={version.language}
          span={spanOf(active)}
          picking={
            citing && citingAt >= 0
              ? {
                  number: citingAt + 1,
                  onCancel: () => setCiting(null),
                  onUse: (cite) => {
                    edit(citing, { cite, uncited_reason: "" });
                    setActive(citing);
                    focusNext.current = `[data-block="${citing}"] textarea`;
                    setCiting(null);
                  },
                }
              : undefined
          }
        />
      )}
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!step.isPending) save(draft, start.row_version);
        }}
      >
        <TextField label={t("version.name")} lang={version.language} dir={direction(version.language)} value={draft.fields.title} maxLength={300} required onChange={(e) => setField("title", e.target.value)} />
        <ol ref={list} aria-label={t("version.blocks")} className="grid gap-3">
          {draft.blocks.map((block, i) => {
            const number = i + 1;
            const before = start.blocks.find((b) => b.key === block.key);
            const linked = spanOf(block.key) !== null;
            return (
              // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- notices focus arriving in a field
              <li
                key={block.key}
                data-block={block.key}
                onFocus={() => setActive(block.key)}
                className={`grid gap-2 rounded-lg border bg-surface p-3 ${active === block.key ? "border-brand outline-1 outline-brand" : "border-line"}`}
              >
                <div className="flex flex-wrap items-end gap-2">
                  <div className="min-w-24 flex-1">
                    <SelectField label={t("version.type", { number })} value={block.type} onChange={(e) => isBlockType(e.target.value) && edit(block.key, { type: e.target.value })}>
                      {BLOCK_TYPES.map((type) => (
                        <option key={type} value={type}>
                          {named(t, "block", type)}
                        </option>
                      ))}
                    </SelectField>
                  </div>
                  <Button data-move="up" disabled={i === 0} aria-label={t("version.up", { number })} onClick={() => move(i, -1)}>
                    <ArrowUp aria-hidden className="size-5" />
                  </Button>
                  <Button data-move="down" disabled={number === draft.blocks.length} aria-label={t("version.down", { number })} onClick={() => move(i, 1)}>
                    <ArrowDown aria-hidden className="size-5" />
                  </Button>
                  <Button aria-label={t("version.remove", { number })} onClick={() => remove(i)}>
                    <Trash2 aria-hidden className="size-5" />
                  </Button>
                </div>
                <TextArea
                  label={t("version.text", { number })}
                  lang={version.language}
                  dir={direction(version.language)}
                  value={block.text}
                  maxLength={4000}
                  required
                  error={!linked && !block.uncited_reason && problemOf(block.key) ? t("version.uncited") : undefined}
                  onChange={(e) => edit(block.key, { text: e.target.value })}
                />
                {before && <BlockFacts block={before} />}
                {!linked && (
                  <TextField label={t("version.why", { number })} value={block.uncited_reason} maxLength={300} onChange={(e) => edit(block.key, { uncited_reason: e.target.value })} />
                )}
                {version.source_id && (
                  <div>
                    <Button aria-label={t("version.cite", { number })} onClick={() => setCiting(block.key)}>
                      {t("version.cite", { number })}
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
        <div>
          <Button onClick={add}>{t("version.addBlock")}</Button>
        </div>
        <TextField label={t("version.escalation")} lang={version.language} dir={direction(version.language)} value={draft.fields.escalation_route} maxLength={300} onChange={(e) => setField("escalation_route", e.target.value)} />
        <details className="rounded-lg border border-line bg-surface p-3">
          <summary className="min-h-11 cursor-pointer content-center font-semibold">{t("version.details")}</summary>
          <div className="grid gap-3 pt-2">
            <p className="text-sm text-muted">{t("version.tagHint")}</p>
            {TAGS.map((name) => (
              <TextField key={name} label={t(`version.${name}`)} value={draft.fields[name]} onChange={(e) => setField(name, e.target.value)} />
            ))}
          </div>
        </details>
        {!conflict && <ErrorNotice error={step.error} />}
        {dirty && <Notice>{t("version.unsaved")}</Notice>}
        {saved && !dirty && <Notice kind="done">{t("app.saved")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={step.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
      {conflict && (
        <ConflictDialog
          base={base}
          mine={draft}
          theirs={draftOf(conflict)}
          onClose={() => setConflict(null)}
          onUse={(merged) => {
            setStart(conflict);
            setDraft(merged);
            setConflict(null);
            save(merged, conflict.row_version);
          }}
        />
      )}
    </div>
  );
}
