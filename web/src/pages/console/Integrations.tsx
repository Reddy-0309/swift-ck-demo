import { useState } from "react";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { HostRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, Empty, ErrorNotice, Field, Modal, Notice, PageHeader, Panel, Pill, formatDate, timeAgo, useToast } from "../../ui/kit";

interface Secret extends HostRow {
  api_key: string;
  signing_secret: string;
}

const STATUS: Record<string, [string, "green" | "amber" | "red"]> = {
  current: ["Up to date", "green"],
  stale: ["Behind the latest package", "amber"],
  withdrawn_content: ["Runs withdrawn guidance", "red"],
};

function CreateModal({ onClose, onCreated }: { onClose: () => void; onCreated: (s: Secret) => void }) {
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [model, setModel] = useState("A");
  const [note, setNote] = useState("");
  const action = useAction<Secret>();
  return (
    <Modal
      open
      title="Connect an app"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button busy={action.busy} disabled={key.length < 3 || name.trim().length < 2} onClick={() => void action.run(() => api.post<Secret>("/hosts", { host_key: key, name: name.trim(), delivery_model: model, kind: "generic", note }), (s) => { onCreated(s); onClose(); })}>
            Connect
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="App name">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Rider app" />
        </Field>
        <Field label="App code" hint="Lowercase letters, numbers and dashes. This is sent with every request.">
          <input value={key} onChange={(e) => setKey(e.target.value.toLowerCase())} placeholder="rider-app" />
        </Field>
        <Field label="How the app gets guidance">
          <select value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="A">Package: the app installs approved guides</option>
            <option value="B">Live service: the app asks each time</option>
          </select>
        </Field>
        <Field label="Note">
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function SecretModal({ secret, onClose }: { secret: Secret; onClose: () => void }) {
  const toast = useToast();
  const copy = (text: string) => void navigator.clipboard?.writeText(text).then(() => toast("Copied"));
  return (
    <Modal open title={`Credentials for ${secret.name}`} onClose={onClose} footer={<Button onClick={onClose}>I have saved them</Button>}>
      <div className="stack">
        <Notice tone="warn">These are shown once. Store them in the app's server configuration, never in the app itself. If lost, create new ones with Rotate.</Notice>
        <Field label="API key">
          <div className="row" style={{ gap: 8 }}>
            <input readOnly value={secret.api_key} className="mono" onFocus={(e) => e.target.select()} />
            <Button variant="secondary" size="sm" onClick={() => copy(secret.api_key)}>Copy</Button>
          </div>
        </Field>
        <Field label="Signing secret" hint="The app's server signs a short-lived claim naming the signed-in user and their role.">
          <div className="row" style={{ gap: 8 }}>
            <input readOnly value={secret.signing_secret} className="mono" onFocus={(e) => e.target.select()} />
            <Button variant="secondary" size="sm" onClick={() => copy(secret.signing_secret)}>Copy</Button>
          </div>
        </Field>
      </div>
    </Modal>
  );
}

export default function Integrations() {
  const { can } = useSession();
  const hosts = useQuery(() => api.get<HostRow[]>("/hosts"), []);
  const [creating, setCreating] = useState(false);
  const [secret, setSecret] = useState<Secret | null>(null);
  const action = useAction();
  const rotate = useAction<Secret>();
  const toast = useToast();
  const manage = can("host.manage");
  const rows = hosts.data ?? [];

  return (
    <div className="page">
      <PageHeader
        title="Integrations"
        subtitle="The apps and learning platforms that deliver this client's guidance, and whether each one is running current content."
        actions={manage ? <Button onClick={() => setCreating(true)}><Icon name="plus" size={16} />Connect an app</Button> : undefined}
      />
      <ErrorNotice error={hosts.error ?? action.error ?? rotate.error} />
      <Notice>
        An app calls the service from its own server with its API key, and vouches for each user with a signed claim. Guides marked “named roles only” are returned only for a role the claim names. They are never sent to the app's browser or stored in a package.
      </Notice>
      <Panel flush>
        {hosts.loading && !hosts.data ? (
          <Empty title="Loading…" />
        ) : rows.length === 0 ? (
          <Empty title="No apps connected yet">Connect the app or LMS that will show this client's guidance.</Empty>
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>App</th>
                  <th>Delivery</th>
                  <th>Content status</th>
                  <th>Last contact</th>
                  {manage && <th><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {rows.map((h) => {
                  const st = h.deployment ? STATUS[h.deployment.status] : null;
                  return (
                    <tr key={h.id}>
                      <td className="title-cell">
                        <strong>{h.name}</strong>
                        <span className="muted small" style={{ display: "block" }}>
                          <code>{h.host_key}</code> · key {h.key_prefix}… {!h.active && <Pill tone="red">Disabled</Pill>}
                        </span>
                        {h.note && <span className="small muted" style={{ display: "block" }}>{h.note}</span>}
                      </td>
                      <td>
                        <Pill tone={h.delivery_model === "B" ? "violet" : "blue"}>{h.delivery_model === "B" ? "Live service" : "Package"}</Pill>
                      </td>
                      <td className="small">
                        {h.delivery_model === "B" ? (
                          <span className="muted">Always current</span>
                        ) : st && h.deployment ? (
                          <>
                            <Pill tone={st[1]}>{st[0]}</Pill>
                            <span className="muted" style={{ display: "block" }}>
                              Runs v{h.deployment.package_version}
                              {h.latest_package_version ? `; latest is v${h.latest_package_version}` : ""}
                            </span>
                            {h.deployment.withdrawn_in_use.length > 0 && <span style={{ display: "block", color: "var(--red)" }}>{h.deployment.withdrawn_in_use.length} withdrawn guides still installed</span>}
                          </>
                        ) : (
                          <span className="muted">Has not reported</span>
                        )}
                      </td>
                      <td className="small muted">{h.last_seen_at ? `${timeAgo(h.last_seen_at)} · ${formatDate(h.last_seen_at, false)}` : "Never"}</td>
                      {manage && (
                        <td>
                          <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                            <Button size="sm" variant="secondary" onClick={() => void rotate.run(() => api.post<Secret>(`/hosts/${h.id}/rotate`), (s) => { setSecret(s); void hosts.reload(); })}>
                              Rotate keys
                            </Button>
                            {h.active && (
                              <Button size="sm" variant="ghost" onClick={() => void action.run(() => api.post(`/hosts/${h.id}/disable`), () => { toast("App disabled"); void hosts.reload(); })}>
                                Disable
                              </Button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {creating && <CreateModal onClose={() => setCreating(false)} onCreated={(s) => { setSecret(s); void hosts.reload(); }} />}
      {secret && <SecretModal secret={secret} onClose={() => setSecret(null)} />}
    </div>
  );
}
