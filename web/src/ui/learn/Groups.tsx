import { useState } from "react";
import { api } from "../../lib/api";
import type { Group, GroupDetail, Person } from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Button, Empty, ErrorNotice, Field, Modal, Panel, SearchInput, useToast } from "../kit";

function NewGroup({ onClose, onCreated }: { onClose: () => void; onCreated: (g: Group) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const action = useAction<Group>();
  return (
    <Modal
      open
      title="New group"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button busy={action.busy} disabled={!name.trim()} onClick={() => void action.run(() => api.post<Group>("/lms/groups", { name: name.trim(), description }), onCreated)}>
            Create group
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Group name" hint="A site, a shift or a team, like “Store 14” or “Night shift”.">
          <input value={name} onChange={(e) => setName(e.target.value)} autoFocus maxLength={120} />
        </Field>
        <Field label="Note (optional)">
          <input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={300} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function Members({ id, onChanged, onDeleted }: { id: string; onChanged: () => void; onDeleted: () => void }) {
  const detail = useQuery(() => api.get<GroupDetail>(`/lms/groups/${id}`), [id]);
  const people = useQuery(() => api.get<Person[]>("/lms/people"), []);
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const action = useAction<{ added: number } | null>();
  const toast = useToast();
  const g = detail.data;
  const inGroup = new Set(g?.people.map((p) => p.id));
  const candidates = (people.data ?? []).filter((p) => !inGroup.has(p.id) && p.name.toLowerCase().includes(q.toLowerCase()));

  const refresh = () => {
    void detail.reload();
    onChanged();
  };

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={detail.error ?? action.error} />
      {g && (
        <>
          <Panel
            title={`${g.name} · ${g.members} ${g.members === 1 ? "person" : "people"}`}
            actions={
              <Button variant="ghost" size="sm" onClick={() => setConfirm(true)}>
                Delete group
              </Button>
            }
            flush
          >
            {g.people.length === 0 ? (
              <Empty title="No one in this group yet">Add people below. Courses assigned to the group reach them straight away.</Empty>
            ) : (
              <ul className="plain-list">
                {g.people.map((p) => (
                  <li key={p.id} className="lx-rule" style={{ padding: "6px 14px" }}>
                    <span>
                      {p.name.replace(/\s*\(.*\)/, "")}
                      {p.work_role && <span className="muted small"> · {p.work_role.replace(/_/g, " ")}</span>}
                    </span>
                    <Button variant="ghost" size="sm" aria-label={`Remove ${p.name} from ${g.name}`} onClick={() => void action.run(async () => { await api.del(`/lms/groups/${g.id}/members/${p.id}`); return null; }, refresh)}>
                      Remove
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="Add people">
            <div className="stack">
              <SearchInput value={q} onChange={setQ} placeholder="Search people" />
              <div className="lx-checks cols" role="group" aria-label="People you can add">
                {candidates.slice(0, 60).map((p) => (
                  <label key={p.id}>
                    <input type="checkbox" checked={picked.includes(p.id)} onChange={() => setPicked(picked.includes(p.id) ? picked.filter((x) => x !== p.id) : [...picked, p.id])} />
                    {p.name.replace(/\s*\(.*\)/, "")}
                    {p.work_role && <span className="muted small"> · {p.work_role.replace(/_/g, " ")}</span>}
                  </label>
                ))}
                {candidates.length === 0 && <span className="muted small">No one else to add.</span>}
              </div>
              <div>
                <Button
                  busy={action.busy}
                  disabled={picked.length === 0}
                  onClick={() =>
                    void action.run(
                      () => api.post<{ added: number } | null>(`/lms/groups/${g.id}/members`, { user_ids: picked }),
                      (r) => {
                        toast(`${r?.added ?? 0} added`);
                        setPicked([]);
                        refresh();
                      },
                    )
                  }
                >
                  Add {picked.length || ""} selected
                </Button>
              </div>
            </div>
          </Panel>
          {confirm && (
            <Modal
              open
              title="Delete this group?"
              onClose={() => setConfirm(false)}
              footer={
                <>
                  <Button variant="secondary" onClick={() => setConfirm(false)}>
                    Keep it
                  </Button>
                  <Button variant="danger" busy={action.busy} onClick={() => void action.run(async () => { await api.del(`/lms/groups/${g.id}`); return null; }, onDeleted)}>
                    Delete group
                  </Button>
                </>
              }
            >
              <p>
                “{g.name}” will be removed, along with any course or path rules that assign by this group. People who are already enrolled keep their progress.
              </p>
            </Modal>
          )}
        </>
      )}
    </div>
  );
}

/** Groups such as “Store 14” or “Night shift”, used to assign courses and paths. */
export function GroupsTab() {
  const groups = useQuery(() => api.get<Group[]>("/lms/groups"), []);
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const rows = groups.data ?? [];
  const active = selected && rows.some((g) => g.id === selected) ? selected : (rows[0]?.id ?? null);

  return (
    <div className="stack">
      <ErrorNotice error={groups.error} />
      <div className="row" style={{ justifyContent: "space-between" }}>
        <p className="muted" style={{ margin: 0 }}>
          Group people by site, shift or team, then assign courses and learning paths to the group.
        </p>
        <Button icon="plus" onClick={() => setCreating(true)}>
          New group
        </Button>
      </div>
      {groups.data && rows.length === 0 ? (
        <Empty title="No groups yet" action={<Button onClick={() => setCreating(true)}>Create the first group</Button>}>
          A group can be a store, a depot, a shift or any team you assign learning to together.
        </Empty>
      ) : (
        <div className="lx-grid-2">
          <Panel flush>
            <ul className="lx-sidelist" aria-label="Groups">
              {rows.map((g) => (
                <li key={g.id}>
                  <button type="button" aria-current={g.id === active} onClick={() => setSelected(g.id)}>
                    <span>{g.name}</span>
                    <span className="muted small">{g.members}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
          {active && <Members key={active} id={active} onChanged={() => void groups.reload()} onDeleted={() => { setSelected(null); void groups.reload(); }} />}
        </div>
      )}
      {creating && (
        <NewGroup
          onClose={() => setCreating(false)}
          onCreated={(g) => {
            setCreating(false);
            setSelected(g.id);
            void groups.reload();
          }}
        />
      )}
    </div>
  );
}
