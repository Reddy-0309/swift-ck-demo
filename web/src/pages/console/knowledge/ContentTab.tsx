import { useState } from "react";
import { api } from "../../../lib/api";
import type { Applicability, Block, BlockType, VersionDetail } from "../../../lib/types";
import { useAction } from "../../../lib/useApi";
import { Procedure } from "../../../ui/Procedure";
import { Icon } from "../../../ui/icons";
import { Button, ErrorNotice, Field, Panel, useToast } from "../../../ui/kit";

const TYPES: BlockType[] = ["step", "warning", "prohibition", "condition", "exception", "escalation", "note"];
const TYPE_NAME: Record<BlockType, string> = {
  step: "Step",
  warning: "Warning",
  prohibition: "Do not",
  condition: "Before you start",
  exception: "Exception",
  escalation: "Escalate",
  note: "Note",
};

const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

export function ContentTab({ version, editable, onSaved }: { version: VersionDetail; editable: boolean; onSaved: () => void }) {
  const source = version.variants.find((v) => v.is_source);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(version.title);
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [app, setApp] = useState<Applicability>(version.applicability);
  const action = useAction();
  const toast = useToast();
  if (!source) return <p className="muted">This version has no source-language content.</p>;
  const ordered = [...source.blocks].sort((a, b) => a.order - b.order);
  const shown = ordered.find((b) => b.id === selected);

  function start() {
    setTitle(version.title);
    setBlocks(ordered.map((b) => ({ ...b })));
    setApp(version.applicability);
    setEditing(true);
  }
  const patch = (i: number, change: Partial<Block>) => setBlocks((bs) => bs.map((b, j) => (j === i ? { ...b, ...change } : b)));

  function save() {
    void action.run(
      () =>
        api.patch(`/versions/${version.id}`, {
          title,
          blocks: blocks.map((b, i) => ({ id: b.id, type: b.type, text: b.text, source_span: b.source_span ?? null, uncertain: !!b.uncertain, uncertainty_note: b.uncertainty_note ?? "", order: i })),
          applicability: app,
        }),
      () => {
        toast("Draft saved");
        setEditing(false);
        onSaved();
      },
    );
  }

  if (editing) {
    return (
      <Panel
        title="Edit draft"
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button size="sm" busy={action.busy} onClick={save}>
              Save draft
            </Button>
          </>
        }
      >
        <div className="stack">
          <ErrorNotice error={action.error} />
          <Field label="Title">
            <input value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          {blocks.map((b, i) => (
            <div key={b.id} className="check" style={{ padding: 12, border: "1px solid var(--line)", borderRadius: 8 }}>
              <div className="row" style={{ gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
                <select value={b.type} onChange={(e) => patch(i, { type: e.target.value as BlockType })} aria-label={`Type of block ${i + 1}`}>
                  {TYPES.map((t) => (
                    <option key={t} value={t}>
                      {TYPE_NAME[t]}
                    </option>
                  ))}
                </select>
                <label className="row small" style={{ gap: 6 }}>
                  <input type="checkbox" checked={!!b.uncertain} onChange={(e) => patch(i, { uncertain: e.target.checked })} />
                  Needs an expert decision
                </label>
                <span className="spacer" />
                <button type="button" className="icon-btn" aria-label="Move up" disabled={i === 0} onClick={() => setBlocks((bs) => { const c = [...bs]; [c[i - 1], c[i]] = [c[i]!, c[i - 1]!]; return c; })}>
                  <Icon name="chevronDown" size={16} className="flip" />
                </button>
                <button type="button" className="icon-btn" aria-label="Move down" disabled={i === blocks.length - 1} onClick={() => setBlocks((bs) => { const c = [...bs]; [c[i + 1], c[i]] = [c[i]!, c[i + 1]!]; return c; })}>
                  <Icon name="chevronDown" size={16} />
                </button>
                <button type="button" className="icon-btn" aria-label="Remove block" disabled={blocks.length === 1} onClick={() => setBlocks((bs) => bs.filter((_, j) => j !== i))}>
                  <Icon name="trash" size={16} />
                </button>
              </div>
              <textarea rows={2} value={b.text} onChange={(e) => patch(i, { text: e.target.value })} aria-label={`Text of block ${i + 1}`} />
              {b.uncertain && <input style={{ marginTop: 6 }} placeholder="What needs deciding?" value={b.uncertainty_note ?? ""} onChange={(e) => patch(i, { uncertainty_note: e.target.value })} />}
              {b.source_span?.quote && <p className="small muted" style={{ marginTop: 6 }}>Source: “{b.source_span.quote}”</p>}
            </div>
          ))}
          <div className="grid-2">
            <Field label="Roles it applies to" hint="Comma-separated role codes.">
              <input value={app.roles.join(", ")} onChange={(e) => setApp({ ...app, roles: list(e.target.value) })} />
            </Field>
            <Field label="Task codes">
              <input value={app.task_ids.join(", ")} onChange={(e) => setApp({ ...app, task_ids: list(e.target.value) })} />
            </Field>
            <Field label="Situation codes">
              <input value={app.situation_codes.join(", ")} onChange={(e) => setApp({ ...app, situation_codes: list(e.target.value) })} />
            </Field>
            <Field label="Equipment models">
              <input value={app.equipment_models.join(", ")} onChange={(e) => setApp({ ...app, equipment_models: list(e.target.value) })} />
            </Field>
            <Field label="Specific equipment">
              <input value={app.asset_ids.join(", ")} onChange={(e) => setApp({ ...app, asset_ids: list(e.target.value) })} />
            </Field>
            <Field label="Who to escalate to">
              <input value={app.escalation_route} onChange={(e) => setApp({ ...app, escalation_route: e.target.value })} />
            </Field>
          </div>
        </div>
      </Panel>
    );
  }

  return (
    <div className="grid-2" style={{ alignItems: "start" }}>
      <Panel
        title={`Approved wording (${source.language.toUpperCase()})`}
        actions={editable ? <Button size="sm" variant="secondary" icon="edit" onClick={start}>Edit</Button> : undefined}
      >
        <Procedure blocks={ordered} lang={source.language} showFlags selectedId={selected} onSelect={(id) => setSelected((s) => (s === id ? null : id))} />
      </Panel>
      <div className="stack">
        <Panel title="Where this wording comes from">
          {shown?.source_span?.quote ? (
            <blockquote className="source-text" style={{ margin: 0 }}>
              {shown.source_span.quote}
              <span className="muted small" style={{ display: "block", marginTop: 8 }}>
                {version.source?.title} · {shown.source_span.section}
              </span>
            </blockquote>
          ) : (
            <p className="muted">Select a block to see the sentence in the client's document it was taken from. Each block quotes the source word for word.</p>
          )}
        </Panel>
        <Panel title="Applies to">
          <dl className="kv">
            <dt>Roles</dt>
            <dd>{version.applicability.roles.join(", ") || "—"}</dd>
            <dt>Tasks</dt>
            <dd>{version.applicability.task_ids.join(", ") || "—"}</dd>
            <dt>Situations</dt>
            <dd>{version.applicability.situation_codes.join(", ") || "Any"}</dd>
            <dt>Equipment</dt>
            <dd>{[...version.applicability.equipment_models, ...version.applicability.asset_ids].join(", ") || "Any"}</dd>
            <dt>Escalate to</dt>
            <dd>{version.applicability.escalation_route || "—"}</dd>
          </dl>
        </Panel>
      </div>
    </div>
  );
}
