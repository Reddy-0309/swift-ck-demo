import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, configureAuth } from "../lib/api";
import type { OrgBrief, Principal } from "../lib/types";

interface SessionValue {
  user: Principal | null;
  /** The organisation whose data is shown. Swift staff can change it; everyone else has one. */
  org: string | null;
  orgs: OrgBrief[];
  currentOrg: OrgBrief | null;
  ready: boolean;
  can: (capability: string) => boolean;
  signIn: (username: string, password: string, tenant: string) => Promise<Principal>;
  signOut: () => void;
  setOrg: (key: string) => void;
  refreshOrgs: () => Promise<void>;
  /** Reload who is signed in (after something about them, like their organisation's branding, changed). */
  refreshMe: () => Promise<void>;
  /** Complete a sign-in that happened elsewhere (single sign-on) with the token it produced. */
  adopt: (token: string) => Promise<Principal>;
}

const Ctx = createContext<SessionValue | null>(null);
const KEY = "swift-ck-session";

interface Stored {
  token: string;
  org: string | null;
}

function load(): Stored | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Stored) : null;
  } catch {
    return null;
  }
}

function save(value: Stored | null): void {
  try {
    if (value) sessionStorage.setItem(KEY, JSON.stringify(value));
    else sessionStorage.removeItem(KEY);
  } catch {
    /* the session then lasts until the page is closed */
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Principal | null>(null);
  const [org, setOrgState] = useState<string | null>(null);
  const [orgs, setOrgs] = useState<OrgBrief[]>([]);
  const [ready, setReady] = useState(false);

  const signOut = useCallback(() => {
    configureAuth({ token: null, org: null });
    save(null);
    setUser(null);
    setOrg(null);
    setOrgs([]);
  }, []);

  function setOrg(key: string | null) {
    configureAuth({ org: key });
    setOrgState(key);
    const stored = load();
    if (stored) save({ ...stored, org: key });
  }

  const start = useCallback(async (token: string, preferred: string | null) => {
    configureAuth({ token, org: preferred, onExpired: () => signOut() });
    const me = await api.get<Principal>("/auth/me");
    const list = await api.get<OrgBrief[]>("/orgs");
    const working = me.is_swift_staff ? (preferred && list.some((o) => o.key === preferred) ? preferred : (list[0]?.key ?? null)) : me.home_org;
    configureAuth({ org: me.is_swift_staff ? working : null });
    setUser(me);
    setOrgs(list);
    setOrgState(working);
    save({ token, org: working });
    return me;
  }, [signOut]);

  useEffect(() => {
    const stored = load();
    if (!stored) {
      setReady(true);
      return;
    }
    start(stored.token, stored.org)
      .catch(() => signOut())
      .finally(() => setReady(true));
  }, [start, signOut]);

  const signIn = useCallback(
    async (username: string, password: string, tenant: string) => {
      const res = await api.post<{ access_token: string }>("/auth/login", { username, password, tenant_id: tenant });
      return start(res.access_token, null);
    },
    [start],
  );

  const adopt = useCallback((token: string) => start(token, null), [start]);
  const refreshMe = useCallback(async () => {
    setUser(await api.get<Principal>("/auth/me"));
  }, []);

  const value = useMemo<SessionValue>(
    () => ({
      user,
      org,
      orgs,
      currentOrg: orgs.find((o) => o.key === org) ?? null,
      ready,
      can: (c) => !!user?.capabilities.includes(c),
      signIn,
      signOut,
      setOrg: (key) => setOrg(key),
      refreshOrgs: async () => setOrgs(await api.get<OrgBrief[]>("/orgs")),
      refreshMe,
      adopt,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [user, org, orgs, ready, signIn, signOut, adopt, refreshMe],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): SessionValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useSession must be used inside SessionProvider");
  return v;
}

/** Workers use the Field app; everyone else uses the Console. */
export function isWorker(user: Principal | null): boolean {
  return !!user && user.roles.length === 1 && user.roles[0] === "worker";
}
