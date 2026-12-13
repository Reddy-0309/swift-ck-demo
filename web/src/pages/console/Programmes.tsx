import { useState } from "react";
import { Link } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { ModuleInfo, Programme } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Coverage } from "../../ui/Coverage";
import { Icon } from "../../ui/icons";
import { Button, Empty, ErrorNotice, Field, Modal, PageHeader, Panel, Pill, RiskPill, StatusPill, useToast } from "../../ui/kit";

interface ObjectRow {
  id: string;
  object_key: string;
  title: string;
  versions: { id: string; version: number; state: string }[];
}

const MODULE_STATUS: Record<ModuleInfo["status"], [string, "green" | "amber" | "red"]> = {
  ready: ["Ready", "green"],
  partial: ["Partly ready", "amber"],
  gap: ["No live guide", "red"],
};

function LinkModal({ programme, module, onClose, onSaved }: { programme: Programme; module: ModuleInfo; onClose: () => void; onSaved: () => void }) {
  const objects = useQuery(() => api.get<ObjectRow[]>("/objects"), []);
  const [picked, setPicked] = useState<string[]>(module.object_keys);
  const action = useAction();
  const toast = useToast();
  return (
    <Modal
      open
      title={`Guides for “${module.titles.en ?? module.code}”`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            busy={action.busy}
            onClick={() =>
              void action.run(
                () => api.put(`/programmes/${programme.id}/modules/${module.id}/knowledge`, { object_keys: picked }),
                () => {
                  toast("Guides linked");
                  onSaved();
                  onClose();
                },
              )
            }
          >
            Save
          </Button>
        </>
      }
    >
      <p className="muted" style={{ marginBottom: 12 }}>Choose the guides learners open from this module. The module shows as ready only when each one is live.</p>
      <ErrorNotice error={objects.error ?? action.error} />
      <div className="stack-sm">
        {(objects.data ?? []).map((o) => (
          <label key={o.object_key} className="choice" style={{ cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={picked.includes(o.object_key)}
              onChange={(e) => setPicked((p) => (e.target.checked ? [...p, o.object_key] : p.filter((k) => k !== o.object_key)))}
            />
            <span>
              <strong>{o.title}</strong>
              <span className="muted small" style={{ display: "block" }}>
                {o.object_key} · {o.versions[0] ? `v${o.versions[0].version} ${o.versions[0].state.replace("_", " ")}` : "no version"}
              </span>
            </span>
          </label>
        ))}
      </div>
    </Modal>
  );
}

function ModuleModal({ programme, onClose, onSaved }: { programme: Programme; onClose: () => void; onSaved: () => void }) {
  const [code, setCode] = useState("");
  const [title, setTitle] = useState("");
  const [minutes, setMinutes] = useState(15);
  const [format, setFormat] = useState("Interactive lesson");
  const [tasks, setTasks] = useState("");
  const action = useAction();
  const toast = useToast();
  return (
    <Modal
      open
      title="Add a module"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            busy={action.busy}
            disabled={!code.trim() || !title.trim()}
            onClick={() =>
              void action.run(
                () =>
                  api.post(`/programmes/${programme.id}/modules`, {
                    code: code.trim(),
                    titles: { en: title.trim() },
                    minutes,
                    format,
                    task_ids: tasks.split(",").map((t) => t.trim()).filter(Boolean),
                  }),
                () => {
                  toast("Module added");
                  onSaved();
                  onClose();
                },
              )
            }
          >
            Add module
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Module code" hint="As it appears in the client's LMS, for example M4.">
          <input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="Title">
          <input value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <div className="grid-2">
          <Field label="Minutes">
            <input type="number" min={1} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
          </Field>
          <Field label="Format">
            <input value={format} onChange={(e) => setFormat(e.target.value)} />
          </Field>
        </div>
        <Field label="Task codes" hint="Comma-separated codes the module covers, such as T-PICKUP.">
          <input value={tasks} onChange={(e) => setTasks(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function ProgrammeModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [code, setCode] = useState("");
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [lms, setLms] = useState("");
  const action = useAction();
  const toast = useToast();
  return (
    <Modal
      open
      title="New programme"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            busy={action.busy}
            disabled={code.trim().length < 2 || title.trim().length < 2}
            onClick={() =>
              void action.run(
                () => api.post("/programmes", { code: code.trim(), title: title.trim(), summary, lms_note: lms }),
                () => {
                  toast("Programme created");
                  onSaved();
                  onClose();
                },
              )
            }
          >
            Create
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Programme code">
          <input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="Title">
          <input value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="Summary">
          <textarea rows={3} value={summary} onChange={(e) => setSummary(e.target.value)} />
        </Field>
        <Field label="Where learners take it" hint="For example: Client LMS · SCORM package.">
          <input value={lms} onChange={(e) => setLms(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export default function Programmes() {
  const { can, currentOrg } = useSession();
  const list = useQuery(() => api.get<Programme[]>("/programmes"), []);
  const [selected, setSelected] = useState<string | null>(null);
  const [linking, setLinking] = useState<ModuleInfo | null>(null);
  const [addingModule, setAddingModule] = useState(false);
  const [creating, setCreating] = useState(false);
  const manage = can("programme.manage");
  const programmes = list.data ?? [];
  const programme = programmes.find((p) => p.id === selected) ?? programmes[0];

  return (
    <div className="page">
      <PageHeader
        title="Programmes"
        subtitle={`E-learning programmes Swift builds for ${currentOrg?.short_name ?? "this client"}, and the guides learners open from each module.`}
        actions={manage ? <Button onClick={() => setCreating(true)}><Icon name="plus" size={16} />New programme</Button> : undefined}
      />
      <ErrorNotice error={list.error} />
      {list.data && programmes.length === 0 && (
        <Empty title="No programmes yet" action={manage ? <Button onClick={() => setCreating(true)}>Create the first programme</Button> : undefined}>
          A programme is the course the client's learners take. Each module links to the guides they use afterwards, at work.
        </Empty>
      )}
      {programmes.length > 1 && (
        <div className="row" style={{ marginBottom: 12, flexWrap: "wrap", gap: 8 }}>
          {programmes.map((p) => (
            <button key={p.id} type="button" className="chip" aria-pressed={p.id === programme?.id} onClick={() => setSelected(p.id)}>
              {p.title}
            </button>
          ))}
        </div>
      )}
      {programme && (
        <Panel
          title={programme.title}
          actions={manage ? <Button size="sm" variant="secondary" onClick={() => setAddingModule(true)}><Icon name="plus" size={14} />Add module</Button> : undefined}
          flush
        >
          <div className="panel-intro">
            <p>{programme.summary}</p>
            <p className="muted small">{programme.lms_note} · {programme.ready_modules} of {programme.modules.length} modules ready</p>
          </div>
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Module</th>
                  <th>Guides learners open</th>
                  <th>Languages</th>
                  <th>Practice</th>
                  <th>Status</th>
                  {manage && <th><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {programme.modules.map((m) => {
                  const [label, tone] = MODULE_STATUS[m.status];
                  return (
                    <tr key={m.id}>
                      <td className="title-cell">
                        <strong>{m.titles.en ?? m.code}</strong>
                        <span className="muted small" style={{ display: "block" }}>
                          {m.code} · {m.format} · {m.minutes} min
                        </span>
                      </td>
                      <td>
                        {m.guides.length === 0 && m.missing.length === 0 && <span className="muted small">None linked</span>}
                        {m.guides.map((g) => (
                          <div key={g.object_key} className="small" style={{ marginBottom: 4 }}>
                            <Link to={`/knowledge?q=${encodeURIComponent(g.object_key)}`}>{g.title}</Link>{" "}
                            <StatusPill state={g.state} /> <RiskPill risk={g.risk_class} />
                          </div>
                        ))}
                        {m.missing.filter((k) => !m.guides.some((g) => g.object_key === k)).map((k) => (
                          <div key={k} className="small muted">
                            Not yet written: {k}
                          </div>
                        ))}
                      </td>
                      <td>{m.guides[0] ? <Coverage languages={m.guides[0].languages} /> : <span className="muted small">—</span>}</td>
                      <td className="num">{m.scenarios > 0 ? m.scenarios : <span className="muted">—</span>}</td>
                      <td>
                        <Pill tone={tone}>{label}</Pill>
                      </td>
                      {manage && (
                        <td>
                          <Button size="sm" variant="ghost" onClick={() => setLinking(m)}>
                            Link guides
                          </Button>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
      {linking && programme && <LinkModal programme={programme} module={linking} onClose={() => setLinking(null)} onSaved={() => void list.reload()} />}
      {addingModule && programme && <ModuleModal programme={programme} onClose={() => setAddingModule(false)} onSaved={() => void list.reload()} />}
      {creating && <ProgrammeModal onClose={() => setCreating(false)} onSaved={() => void list.reload()} />}
    </div>
  );
}
