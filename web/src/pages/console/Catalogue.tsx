import { useState } from "react";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { ContextCodeRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, Empty, ErrorNotice, Field, Modal, PageHeader, Panel, useToast } from "../../ui/kit";

const GROUPS: { kind: string; title: string; blurb: string; example: string }[] = [
  { kind: "task", title: "Tasks", blurb: "The jobs people do that guides explain, such as cleaning a spill.", example: "T-SPILL" },
  { kind: "role", title: "Jobs", blurb: "Who does the work. A worker's job decides which guides they are offered.", example: "store_associate" },
  { kind: "asset", title: "Equipment", blurb: "Specific machines or locations a guide can be limited to.", example: "FORKLIFT-02" },
  { kind: "situation", title: "Situations", blurb: "Something unusual that changes the steps, such as a leak.", example: "leaking_contents" },
];

function AddModal({ kind, example, onClose, onDone }: { kind: string; example: string; onClose: () => void; onDone: () => void }) {
  const [code, setCode] = useState("");
  const [label, setLabel] = useState("");
  const action = useAction();
  return (
    <Modal
      open
      title="Add to the catalogue"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button busy={action.busy} disabled={!/^[A-Za-z][A-Za-z0-9_.-]{1,63}$/.test(code) || label.trim().length < 2} onClick={() => void action.run(() => api.post("/context-codes", { kind, code, label: label.trim() }), () => { onDone(); onClose(); })}>
            Add
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Name people see">
          <input value={label} onChange={(e) => setLabel(e.target.value)} />
        </Field>
        <Field label="Code" hint={`Used by apps and guides, for example ${example}. Letters, numbers, dots, dashes and underscores.`}>
          <input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export default function Catalogue() {
  const { currentOrg } = useSession();
  const codes = useQuery(() => api.get<ContextCodeRow[]>("/context-codes"), [currentOrg?.key]);
  const [adding, setAdding] = useState<{ kind: string; example: string } | null>(null);
  const toast = useToast();
  const rows = codes.data ?? [];
  return (
    <div className="page">
      <PageHeader title="Catalogue" subtitle={`The tasks, jobs, equipment and situations ${currentOrg?.name ?? "this client"}'s guides and apps refer to.`} />
      <ErrorNotice error={codes.error} />
      <div className="stack" style={{ gap: 16 }}>
        {GROUPS.map((g) => {
          const items = rows.filter((r) => r.kind === g.kind);
          return (
            <Panel
              key={g.kind}
              title={g.title}
              actions={<Button variant="secondary" size="sm" onClick={() => setAdding({ kind: g.kind, example: g.example })}><Icon name="plus" size={14} />Add</Button>}
            >
              <p className="muted small" style={{ marginTop: 0 }}>{g.blurb}</p>
              {items.length === 0 ? (
                <Empty title={`No ${g.title.toLowerCase()} yet`}>Add the first one so guides can be matched to it.</Empty>
              ) : (
                <ul className="plain-list">
                  {items.map((i) => (
                    <li key={i.id} className="row" style={{ justifyContent: "space-between" }}>
                      <span>{i.label}</span>
                      <code className="muted small">{i.code}</code>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          );
        })}
      </div>
      {adding && <AddModal kind={adding.kind} example={adding.example} onClose={() => setAdding(null)} onDone={() => { toast("Added"); void codes.reload(); }} />}
    </div>
  );
}
