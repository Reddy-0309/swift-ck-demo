import { useState } from "react";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { ContextOptions, PersonRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { PeopleImport } from "../../ui/PeopleImport";
import { Button, Empty, ErrorNotice, Field, Modal, Notice, PageHeader, Panel, Pill, formatDate, useToast } from "../../ui/kit";

const ROLE_LABELS: Record<string, string> = {
  admin: "Platform admin",
  author: "Content author",
  sme: "Expert reviewer",
  bilingual_reviewer: "Bilingual reviewer",
  hazard_reviewer: "Safety checker",
  analyst: "Analyst",
  client_admin: "Client admin",
  learning_lead: "Learning lead",
  worker: "Worker",
};

interface Listing {
  users: PersonRow[];
  assignable_roles: string[];
}

function AddModal({ roles, workRoles, onClose, onDone }: { roles: string[]; workRoles: { code: string; label: string }[]; onClose: () => void; onDone: () => void }) {
  const [chosen, setForm] = useState({ display_name: "", username: "", role: "", work_role: "", password: "" });
  // Until the person picks a role, offer worker (or the first role the list allows).
  const form = { ...chosen, role: chosen.role || (roles.includes("worker") ? "worker" : (roles[0] ?? "")) };
  const action = useAction();
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const valid = form.display_name.trim().length > 0 && /^[a-z0-9][a-z0-9._-]{2,}$/.test(form.username) && form.password.length >= 8 && (form.role !== "worker" || form.work_role !== "");
  return (
    <Modal
      open
      title="Add a person"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            busy={action.busy}
            disabled={!valid}
            onClick={() => void action.run(() => api.post("/users", { ...form, display_name: form.display_name.trim(), work_role: form.work_role || null }), () => { onDone(); onClose(); })}
          >
            Add person
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Name">
          <input value={form.display_name} onChange={set("display_name")} />
        </Field>
        <Field label="Username" hint="Lowercase letters, numbers, dots and dashes. At least 3 characters.">
          <input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value.toLowerCase() })} />
        </Field>
        <Field label="Role">
          <select value={form.role} onChange={set("role")}>
            {roles.map((r) => (
              <option key={r} value={r}>{ROLE_LABELS[r] ?? r}</option>
            ))}
          </select>
        </Field>
        {form.role === "worker" && (
          <Field label="Job" hint={workRoles.length === 0 ? "This organisation has no jobs yet. Add them in the Catalogue first." : "Decides which guides this person is offered."}>
            <select value={form.work_role} onChange={set("work_role")}>
              <option value="">Choose a job…</option>
              {workRoles.map((w) => (
                <option key={w.code} value={w.code}>{w.label}</option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Temporary password" hint="At least 8 characters. Share it securely; the person should change it after signing in.">
          <input type="password" autoComplete="new-password" value={form.password} onChange={set("password")} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function ResetModal({ person, onClose }: { person: PersonRow; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const action = useAction();
  const toast = useToast();
  return (
    <Modal
      open
      title={`Reset password for ${person.display_name}`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button busy={action.busy} disabled={password.length < 8} onClick={() => void action.run(() => api.patch(`/users/${person.id}`, { password }), () => { toast("Password reset"); onClose(); })}>
            Reset password
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="New password" hint="At least 8 characters.">
          <input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export default function People() {
  const { currentOrg, user } = useSession();
  const list = useQuery(() => api.get<Listing>("/users"), [currentOrg?.key]);
  const options = useQuery(() => api.get<ContextOptions>("/knowledge/context-options"), [currentOrg?.key]);
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const [resetting, setResetting] = useState<PersonRow | null>(null);
  const toggle = useAction();
  const toast = useToast();
  const rows = list.data?.users ?? [];
  const workRoles = options.data?.catalogue.role ?? [];
  const jobLabel = (code: string | null) => (code ? workRoles.find((w) => w.code === code)?.label ?? code : "—");

  return (
    <div className="page">
      <PageHeader
        title="People"
        subtitle={`Who can sign in to ${currentOrg?.name ?? "this organisation"} and what they can do.`}
        actions={
          <>
            {currentOrg?.kind === "client" && (
              <Button variant="secondary" onClick={() => setImporting(true)}>
                <Icon name="upload" size={16} />Add from a file
              </Button>
            )}
            <Button onClick={() => setAdding(true)}><Icon name="plus" size={16} />Add a person</Button>
          </>
        }
      />
      <ErrorNotice error={list.error ?? toggle.error} />
      <Notice>Changes here are recorded in Activity. Deactivated people can no longer sign in; their past actions stay on record.</Notice>
      <Panel flush>
        {list.loading && !list.data ? (
          <Empty title="Loading…" />
        ) : rows.length === 0 ? (
          <Empty title="No one yet">Add the first person for this organisation.</Empty>
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table table-cards">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Role</th>
                  <th>Job</th>
                  <th className="hide-m">Added</th>
                  <th><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id}>
                    <td className="title-cell">
                      <strong>{p.display_name}</strong>
                      <span className="muted small" style={{ display: "block" }}>
                        {p.username} {!p.active && <Pill tone="red">Deactivated</Pill>}
                      </span>
                    </td>
                    <td data-label="Role">{p.roles.map((r) => ROLE_LABELS[r] ?? r).join(", ")}</td>
                    <td data-label="Job">{jobLabel(p.work_role)}</td>
                    <td className="small muted hide-m">{formatDate(p.created_at)}</td>
                    <td className="actions">
                      <Button variant="ghost" size="sm" onClick={() => setResetting(p)}>Reset password</Button>
                      {p.id !== user?.user_id && (
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={toggle.busy}
                          onClick={() => void toggle.run(() => api.patch(`/users/${p.id}`, { active: !p.active }), () => { toast(p.active ? "Deactivated" : "Reactivated"); list.reload(); })}
                        >
                          {p.active ? "Deactivate" : "Reactivate"}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {adding && <AddModal roles={list.data?.assignable_roles ?? []} workRoles={workRoles} onClose={() => setAdding(false)} onDone={() => { toast("Person added"); list.reload(); }} />}
      {importing && <PeopleImport onClose={() => setImporting(false)} onDone={() => void list.reload()} />}
      {resetting && <ResetModal person={resetting} onClose={() => setResetting(null)} />}
    </div>
  );
}
