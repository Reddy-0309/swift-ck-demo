import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { isWorker, useSession } from "../app/session";
import { api, apiUrl } from "../lib/api";
import type { DemoUserGroup } from "../lib/types";
import { BrandGlyph } from "../ui/Brand";
import { Button, ErrorNotice, Notice, initials } from "../ui/kit";
import { useAction } from "../lib/useApi";

const FLOW = [
  "Swift receives the client's SOPs with the course brief. Drafts quote them word for word.",
  "A named expert reviews, classifies the risk and publishes. Nobody approves their own work.",
  "Each language is approved separately, with an independent safety check.",
  "The approved guides ship with the e-learning modules and open on the job.",
  "Each client sees what learners asked for at work, and where guidance is missing.",
];

function roleLabel(roles: string[], workRole: string | null): string {
  if (workRole) return workRole.replace(/_/g, " ");
  return roles.map((r) => r.replace(/_/g, " ")).join(", ");
}

export function SignInPage() {
  const { user, signIn } = useSession();
  const [groups, setGroups] = useState<DemoUserGroup[]>([]);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [tenant, setTenant] = useState("swift");
  const action = useAction();
  const [params] = useSearchParams();
  const ssoError = params.get("sso_error");
  const [sso, setSso] = useState<{ org: string; name: string } | null>(null);

  useEffect(() => {
    api.get<DemoUserGroup[]>("/auth/demo-users").then(setGroups, () => setGroups([]));
  }, []);

  // Does this organisation have single sign-on? Ask once the person stops typing the code.
  useEffect(() => {
    const code = tenant.trim().toLowerCase();
    setSso(null);
    if (code.length < 2) return;
    const timer = window.setTimeout(() => {
      api
        .get<{ enabled: boolean; name: string }>(`/auth/sso/${encodeURIComponent(code)}/status`)
        .then((r) => r.enabled && setSso({ org: code, name: r.name }), () => undefined);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [tenant]);

  if (user) return <Navigate to={isWorker(user) ? "/field" : "/"} replace />;

  const submit = (u: string, p: string, t: string) => void action.run(() => signIn(u, p, t));
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    submit(username.trim(), password, tenant.trim());
  };
  const swift = groups.find((g) => g.kind === "swift");
  const clients = groups.filter((g) => g.kind === "client");

  return (
    <div className="signin">
      <header className="signin-intro">
        <span className="brand-mark">
          <BrandGlyph size={22} />
        </span>
        <h1>The course ends. The job doesn't.</h1>
        <p>
          Swift Solutions builds e-learning programmes for organisations. Swift Knowledge adds what learners need afterwards: the client's approved procedures, on the
          job, in their own language, with practice and evidence for the client.
        </p>
        <ol>
          {FLOW.map((text, i) => (
            <li key={text}>
              <b>{i + 1}</b>
              <span>{text}</span>
            </li>
          ))}
        </ol>
        {groups.length > 0 && <p className="foot">Demonstration environment: five fictional client organisations, synthetic content and 90 days of sample usage.</p>}
      </header>
      <main className="signin-main">
        <h2>Sign in</h2>
        {ssoError && (
          <div style={{ maxWidth: 420, marginBottom: 12 }}>
            <Notice tone="warn">{ssoError}</Notice>
          </div>
        )}
        <form className="stack" onSubmit={onSubmit} style={{ maxWidth: 420 }}>
          <label className="field">
            <span className="field-label">Organisation code</span>
            <input value={tenant} onChange={(e) => setTenant(e.target.value)} autoComplete="organization" required />
          </label>
          <label className="field">
            <span className="field-label">Username</span>
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required />
          </label>
          <label className="field">
            <span className="field-label">Password</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </label>
          <ErrorNotice error={action.error} />
          <Button type="submit" busy={action.busy}>
            Sign in
          </Button>
          {sso && (
            <>
              <p className="muted small" style={{ margin: 0, textAlign: "center" }}>
                or
              </p>
              <a className="btn btn-secondary" href={apiUrl(`/api/auth/sso/${encodeURIComponent(sso.org)}/start`)}>
                Sign in with {sso.name}
              </a>
            </>
          )}
        </form>

        {groups.length > 0 && (
          <>
            <h2 style={{ marginTop: 32 }}>Or open the demonstration as</h2>
            {swift && (
              <div className="persona-group">
                <h3>Swift Solutions team</h3>
                <p>Opens the Console: client SOPs, review and approval, languages, media, packages and insights.</p>
                <div className="personas">
                  {swift.users.map((u) => (
                    <button key={u.username} type="button" className="persona" onClick={() => submit(u.username, "demo1234", swift.org)}>
                      <span className="avatar">{initials(u.display_name)}</span>
                      <span>
                        <strong>{u.display_name.replace(/\s*\(.*\)/, "")}</strong>
                        <span className="role">{roleLabel(u.roles, u.work_role)}</span>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div className="persona-group">
              <h3>Client organisations</h3>
              <p>Client managers open the Console for their own organisation. Learners open the Field app they would use at work.</p>
              {clients.map((g) => (
                <div key={g.org} className="client-group">
                  <h4>
                    <span className="client-dot" style={{ background: g.colour }} />
                    {g.name}
                  </h4>
                  <div className="personas">
                    {g.users.map((u) => (
                      <button key={u.username} type="button" className="persona" onClick={() => submit(u.username, "demo1234", g.org)}>
                        <span className="avatar">{initials(u.display_name)}</span>
                        <span>
                          <strong>{u.display_name.replace(/\s*\(.*\)/, "")}</strong>
                          <span className="role">{roleLabel(u.roles, u.work_role)}</span>
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
