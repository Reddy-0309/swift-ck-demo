import { useRef, useState } from "react";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import { brandVars, contrastRatio, type Brand, type OrgSettings, type SsoSettings } from "../../lib/lms";
import type { ContextOptions } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { BrandGlyph } from "../../ui/Brand";
import { Button, ErrorNotice, Field, Notice, PageHeader, Panel, Pill, Tabs, useToast } from "../../ui/kit";

type Tab = "brand" | "sso";
const MAX_LOGO = 200 * 1024;

function readAsDataUri(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error("The image could not be read."));
    r.readAsDataURL(file);
  });
}

function BrandPanel() {
  const { refreshMe, currentOrg } = useSession();
  const settings = useQuery(() => api.get<OrgSettings>("/lms/settings"), [currentOrg?.key]);
  const [colour, setColour] = useState<string | null>(null);
  const [logo, setLogo] = useState<string | null | undefined>(undefined); // undefined: unchanged
  const [fileError, setFileError] = useState<string | null>(null);
  const save = useAction<Brand>();
  const toast = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const b = settings.data?.brand;
  const chosen = colour ?? b?.colour ?? "#1f4f99";
  const shownLogo = logo === undefined ? (b?.logo ?? null) : logo;
  const valid = /^#[0-9a-f]{6}$/i.test(chosen);
  const ratio = valid ? contrastRatio(chosen) : 0;
  const tooLight = valid && ratio < 4.5;
  const changed = colour !== null || logo !== undefined;

  async function pick(file: File | undefined) {
    setFileError(null);
    if (!file) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) return setFileError("Use a PNG, JPEG or WebP image.");
    if (file.size > MAX_LOGO) return setFileError("The logo must be under 200 KB. Try a smaller image.");
    setLogo(await readAsDataUri(file));
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={settings.error ?? save.error} />
      {b && (
        <>
          <Panel title="Colour and logo">
            <div className="stack">
              <p className="muted" style={{ margin: 0 }}>
                Learners see your logo and colour in their app, and on the certificates they earn.
              </p>
              <div className="row wrap" style={{ gap: 16, alignItems: "flex-end" }}>
                <Field label="Colour" hint="Used for buttons and highlights. Dark enough for white text.">
                  <span className="row" style={{ gap: 8 }}>
                    <input type="color" aria-label="Pick a colour" value={valid ? chosen : "#1f4f99"} onChange={(e) => setColour(e.target.value)} style={{ width: 48, height: 40, padding: 2 }} />
                    <input aria-label="Colour as hex" value={chosen} onChange={(e) => setColour(e.target.value.startsWith("#") ? e.target.value : `#${e.target.value}`)} maxLength={7} style={{ width: 110 }} />
                  </span>
                </Field>
                <Field label="Logo" hint="PNG, JPEG or WebP, under 200 KB. A wide logo on a transparent or white background works best.">
                  <span className="row wrap" style={{ gap: 8 }}>
                    <input ref={fileInput} type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => void pick(e.target.files?.[0])} />
                    {shownLogo && (
                      <Button variant="ghost" size="sm" onClick={() => { setLogo(null); if (fileInput.current) fileInput.current.value = ""; }}>
                        Remove logo
                      </Button>
                    )}
                  </span>
                </Field>
              </div>
              {tooLight && <Notice tone="warn">That colour is too light for white text (contrast {ratio.toFixed(1)} to 1; it needs at least 4.5). Pick a darker one so buttons stay readable.</Notice>}
              {!valid && <Notice tone="warn">Enter the colour as six digits, like #1f4f99.</Notice>}
              {fileError && <Notice tone="warn">{fileError}</Notice>}
              <div>
                <Button
                  busy={save.busy}
                  disabled={!changed || !valid || tooLight}
                  onClick={() =>
                    void save.run(
                      () => api.put<Brand>("/lms/settings/brand", { ...(colour !== null ? { colour: chosen } : {}), ...(logo !== undefined ? { logo: logo ?? "" } : {}) }),
                      (r) => {
                        settings.setData((prev) => (prev ? { ...prev, brand: r } : prev));
                        setColour(null);
                        setLogo(undefined);
                        void refreshMe();
                        toast("Branding saved");
                      },
                    )
                  }
                >
                  Save branding
                </Button>
              </div>
            </div>
          </Panel>
          <Panel title="Preview">
            <div className="lx-brand-preview" style={(valid && !tooLight ? brandVars(chosen) : brandVars(b.colour)) as React.CSSProperties}>
              <div className="field-top" style={{ position: "static" }}>
                {shownLogo ? (
                  <img className="field-logo" src={shownLogo} alt="" />
                ) : (
                  <span className="brand-mark">
                    <BrandGlyph size={16} />
                  </span>
                )}
                <span className="title">
                  <strong>{b.short_name}</strong>
                  <span>Guides by Swift Solutions</span>
                </span>
              </div>
              <div style={{ padding: 16 }}>
                <button type="button" className="btn btn-lg" tabIndex={-1}>
                  Start course
                </button>
              </div>
            </div>
          </Panel>
        </>
      )}
    </div>
  );
}

function SsoPanel() {
  const { currentOrg } = useSession();
  const sso = useQuery(() => api.get<SsoSettings>("/sso"), [currentOrg?.key]);
  const options = useQuery(() => api.get<ContextOptions>("/knowledge/context-options"), [currentOrg?.key]);
  const [form, setForm] = useState<Partial<SsoSettings> & { client_secret?: string; domains?: string }>({});
  const save = useAction<SsoSettings>();
  const test = useAction<{ ok: boolean; issuer?: string; message?: string }>();
  const toast = useToast();
  const s = sso.data;
  const v = { ...s, ...form } as SsoSettings & { client_secret?: string; domains?: string };
  const domains = form.domains ?? (s?.email_domains ?? []).join(", ");
  const workRoles = options.data?.catalogue.role ?? [];
  const set = <K extends keyof SsoSettings | "client_secret" | "domains">(k: K, val: unknown) => setForm({ ...form, [k]: val });
  const body = () => ({
    enabled: v.enabled ?? false,
    issuer: (v.issuer ?? "").trim(),
    client_id: (v.client_id ?? "").trim(),
    client_secret: form.client_secret || null,
    email_domains: domains.split(/[\s,;]+/).filter(Boolean),
    default_role: v.default_role ?? "worker",
    default_work_role: v.default_work_role || null,
    auto_provision: v.auto_provision ?? true,
  });

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={sso.error ?? save.error} />
      {s && (
        <Panel title="Sign in with your organisation's login" actions={<Pill tone={s.enabled ? "green" : "gray"}>{s.enabled ? "On" : "Off"}</Pill>}>
          <div className="stack">
            <p className="muted" style={{ margin: 0 }}>
              Let people sign in with the account they already use at work (Microsoft Entra ID, Okta, Google Workspace or any OpenID Connect provider). Passwords stay with you.
            </p>
            <Notice>
              In your provider, register a web application with this redirect address: <code>{s.redirect_uri}</code>. Then paste the provider address, client ID and client secret below.
            </Notice>
            <Field label="Provider address" hint="The issuer, for example https://login.microsoftonline.com/<tenant>/v2.0 or https://your-company.okta.com">
              <input value={v.issuer ?? ""} onChange={(e) => set("issuer", e.target.value)} placeholder="https://" />
            </Field>
            <div className="grid-2">
              <Field label="Client ID">
                <input value={v.client_id ?? ""} onChange={(e) => set("client_id", e.target.value)} autoComplete="off" />
              </Field>
              <Field label="Client secret" hint={s.has_secret ? "A secret is saved. Leave blank to keep it." : "Stored encrypted. Never shown again."}>
                <input type="password" value={form.client_secret ?? ""} onChange={(e) => set("client_secret", e.target.value)} autoComplete="new-password" placeholder={s.has_secret ? "••••••••" : ""} />
              </Field>
            </div>
            <Field label="Allowed email domains" hint="Only people with an email at these domains can sign in, for example acme.com. Separate several with commas.">
              <input value={domains} onChange={(e) => set("domains", e.target.value)} placeholder="acme.com" />
            </Field>
            <label className="check">
              <input type="checkbox" checked={v.auto_provision ?? true} onChange={(e) => set("auto_provision", e.target.checked)} />
              Create an account the first time someone signs in
            </label>
            {(v.auto_provision ?? true) && (
              <div className="grid-2">
                <Field label="New people start as">
                  <select value={v.default_role ?? "worker"} onChange={(e) => set("default_role", e.target.value)}>
                    <option value="worker">Worker</option>
                    <option value="learning_lead">Learning lead</option>
                    <option value="client_admin">Client admin</option>
                  </select>
                </Field>
                {(v.default_role ?? "worker") === "worker" && (
                  <Field label="Starting job" hint="Decides which guides they are offered. Change it later in People.">
                    <select value={v.default_work_role ?? ""} onChange={(e) => set("default_work_role", e.target.value)}>
                      <option value="">Choose a job…</option>
                      {workRoles.map((w) => (
                        <option key={w.code} value={w.code}>
                          {w.label}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
              </div>
            )}
            <label className="check">
              <input type="checkbox" checked={v.enabled ?? false} onChange={(e) => set("enabled", e.target.checked)} />
              Turn on single sign-on
            </label>
            {test.result && <Notice tone={test.result.ok ? "ok" : "warn"}>{test.result.ok ? `The provider answered and identifies itself as ${test.result.issuer}.` : (test.result.message ?? "The provider could not be reached.")}</Notice>}
            <ErrorNotice error={test.error} />
            <div className="row wrap">
              <Button
                busy={save.busy}
                onClick={() =>
                  void save.run(
                    () => api.put<SsoSettings>("/sso", body()),
                    (r) => {
                      sso.setData(r);
                      setForm({});
                      toast(r.enabled ? "Single sign-on is on" : "Saved");
                    },
                  )
                }
              >
                Save
              </Button>
              <Button variant="secondary" busy={test.busy} disabled={!(v.issuer ?? "").trim()} onClick={() => void test.run(() => api.post("/sso/test", body()))}>
                Test the connection
              </Button>
            </div>
            <p className="muted small" style={{ margin: 0 }}>
              People you add by hand can still sign in with a password. Sign-in is checked against the provider’s signing keys and the email domains above.
            </p>
          </div>
        </Panel>
      )}
    </div>
  );
}

export default function OrgSettings() {
  const { currentOrg, can } = useSession();
  const [tab, setTab] = useState<Tab>(can("lms.manage") ? "brand" : "sso");
  const client = currentOrg?.kind === "client";
  const tabs = [
    ...(can("lms.manage") ? [{ id: "brand" as const, label: "Branding" }] : []),
    ...(can("user.manage") && client ? [{ id: "sso" as const, label: "Single sign-on" }] : []),
  ];
  return (
    <div className="page">
      <PageHeader title="Settings" subtitle={`How ${currentOrg?.short_name ?? "this organisation"} looks to learners and how people sign in.`} />
      {tabs.length > 1 && <Tabs value={tab} onChange={setTab} tabs={tabs} />}
      {tab === "brand" && can("lms.manage") && <BrandPanel />}
      {tab === "sso" && can("user.manage") && client && <SsoPanel />}
      {tabs.length === 0 && <Notice>Settings are available for client organisations.</Notice>}
    </div>
  );
}
