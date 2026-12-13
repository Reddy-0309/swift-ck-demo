import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { PortfolioRow } from "../../lib/types";
import { LANGUAGES, LANGUAGE_NAMES } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, ErrorNotice, Field, Modal, PageHeader, Panel, Pill, Stat, timeAgo, useToast } from "../../ui/kit";

function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
}

function NewClient({ onClose, onCreated }: { onClose: () => void; onCreated: (key: string) => void }) {
  const [name, setName] = useState("");
  const [shortName, setShortName] = useState("");
  const [key, setKey] = useState("");
  const [industry, setIndustry] = useState("");
  const [model, setModel] = useState("A");
  const [languages, setLanguages] = useState<string[]>(["en"]);
  const action = useAction<{ key: string }>();
  const finalKey = key || slug(name);
  const valid = name.trim().length >= 2 && shortName.trim().length >= 2 && /^[a-z][a-z0-9-]{2,40}$/.test(finalKey);
  const toggle = (l: string) => setLanguages((cur) => (l === "en" ? cur : cur.includes(l) ? cur.filter((x) => x !== l) : [...cur, l]));
  return (
    <Modal
      open
      title="Add a client"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            busy={action.busy}
            disabled={!valid}
            onClick={() => void action.run(() => api.post<{ key: string }>("/orgs", { key: finalKey, name: name.trim(), short_name: shortName.trim(), industry, delivery_model: model, languages }), (o) => { onCreated(o.key); onClose(); })}
          >
            Add client
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="Organisation name">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Harbour Foods Ltd" />
        </Field>
        <Field label="Short name" hint="Shown in the organisation switcher.">
          <input value={shortName} onChange={(e) => setShortName(e.target.value)} placeholder="Harbour" />
        </Field>
        <Field label="Code" hint="Used in sign-in and integrations. Lowercase letters, numbers and dashes.">
          <input value={finalKey} onChange={(e) => setKey(e.target.value.toLowerCase())} />
        </Field>
        <Field label="Industry">
          <input value={industry} onChange={(e) => setIndustry(e.target.value)} />
        </Field>
        <Field label="How their apps get guidance">
          <select value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="A">Package: apps install approved guides</option>
            <option value="B">Live service: apps ask each time</option>
          </select>
        </Field>
        <Field label="Languages" hint="English is always included. Each language still needs its own review before it goes live.">
          <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
            {LANGUAGES.map((l) => (
              <label key={l} className="row" style={{ gap: 6 }}>
                <input type="checkbox" checked={languages.includes(l)} disabled={l === "en"} onChange={() => toggle(l)} />
                {LANGUAGE_NAMES[l].english}
              </label>
            ))}
          </div>
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export default function Clients() {
  const [adding, setAdding] = useState(false);
  const toast = useToast();
  const navigate = useNavigate();
  const { setOrg, refreshOrgs } = useSession();
  const portfolio = useQuery(() => api.get<{ organisations: PortfolioRow[] }>("/portfolio"), []);
  const rows = portfolio.data?.organisations ?? [];
  const totals = rows.reduce(
    (t, r) => ({ live: t.live + r.counts.live, views: t.views + r.views_30d, modules: t.modules + r.modules, ready: t.ready + r.ready_modules }),
    { live: 0, views: 0, modules: 0, ready: 0 },
  );

  function open(key: string, to: string) {
    setOrg(key);
    navigate(to);
  }

  return (
    <div className="page">
      <PageHeader title="Clients" subtitle="Every organisation Swift builds e-learning for, and how ready its guidance is." actions={<Button onClick={() => setAdding(true)}><Icon name="plus" size={16} />Add a client</Button>} />
      <ErrorNotice error={portfolio.error} />
      {rows.length > 0 && (
        <div className="stats">
          <Stat value={rows.length} label="Client organisations" />
          <Stat value={`${totals.ready}/${totals.modules}`} label="Course modules with live guides" />
          <Stat value={totals.live} label="Live guides" />
          <Stat value={totals.views.toLocaleString()} label="Guide requests, last 30 days" />
        </div>
      )}
      <Panel flush>
        <div className="table-wrap" tabIndex={0}>
          <table className="table table-cards">
            <thead>
              <tr>
                <th>Client</th>
                <th>Delivery</th>
                <th>Modules ready</th>
                <th className="hide-m">Live guides</th>
                <th className="hide-m">Requests (30 days)</th>
                <th className="hide-m">Package</th>
                <th><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className="clickable" onClick={() => open(r.key, "/programmes")}>
                  <td className="title-cell">
                    <span className="row">
                      <span className="client-dot" style={{ background: r.colour }} />
                      <span>
                        <strong>{r.name}</strong>
                        <span className="muted small" style={{ display: "block" }}>
                          {r.industry} · {r.workforce} learners
                        </span>
                      </span>
                    </span>
                  </td>
                  <td data-label="Delivery">
                    <Pill tone={r.delivery_model === "B" ? "violet" : "blue"}>{r.delivery_model === "B" ? "Live service" : "Package"}</Pill>
                  </td>
                  <td className="num" data-label="Modules ready">
                    {r.ready_modules}/{r.modules}
                  </td>
                  <td className="num hide-m">
                    {r.counts.live}
                    {r.counts.in_progress > 0 && <span className="muted small"> (+{r.counts.in_progress} in progress)</span>}
                  </td>
                  <td className="num hide-m">{r.views_30d.toLocaleString()}</td>
                  <td className="small hide-m nowrap">{r.latest_package ? `v${r.latest_package.package_version} · ${timeAgo(r.latest_package.generated_at)}` : <span className="muted">{r.delivery_model === "B" ? "Not needed" : "None yet"}</span>}</td>
                  <td className="hide-m">
                    <Icon name="chevronRight" size={16} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      {adding && (
        <NewClient
          onClose={() => setAdding(false)}
          onCreated={(key) => {
            toast("Client added. Next, set up their tasks and jobs.");
            void refreshOrgs().then(() => open(key, "/catalogue"));
          }}
        />
      )}
    </div>
  );
}
