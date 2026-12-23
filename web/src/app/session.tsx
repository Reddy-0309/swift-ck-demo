import { useQueryClient } from "@tanstack/react-query";
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { client, HOME, refresh, session as connection, unwrap, type Me, type Org, type Schemas } from "@/lib/api";
import { isLanguage, useI18n } from "@/lib/i18n";

type State =
  | { status: "loading" }
  | { status: "error"; error: unknown }
  | { status: "out"; ended: boolean }
  | { status: "in"; me: Me; org: Org; moved?: boolean };

interface Session {
  state: State;
  /** After sign-in or enrolment: load who this is. */
  begin: (token: Schemas["TokenOut"]) => Promise<void>;
  reload: () => Promise<void>;
  signOut: () => Promise<void>;
  enter: (orgId: string) => Promise<void>;
  leave: () => Promise<void>;
}

const Context = createContext<Session | null>(null);

const loadOrg = () => unwrap(client.GET("/api/org"));

export function SessionProvider({ children }: { children: ReactNode }) {
  const queries = useQueryClient();
  const { setLanguage } = useI18n();
  const [state, setState] = useState<State>({ status: "loading" });

  const load = useCallback(async () => {
    const me = await unwrap(client.GET("/api/me", HOME));
    if (isLanguage(me.language)) setLanguage(me.language);
    let org = me.org;
    if (me.working_in) {
      connection.actIn(me.working_in);
      try {
        org = await loadOrg();
      } catch {
        connection.actIn(""); // no longer assigned to this client: start at home
      }
    }
    setState({ status: "in", me, org });
  }, [setLanguage]);

  const start = useCallback(async () => {
    try {
      if (await refresh()) await load();
      else setState({ status: "out", ended: false });
    } catch (error) {
      setState({ status: "error", error });
    }
  }, [load]);

  const end = useCallback(
    (ended: boolean) => {
      connection.clear();
      queries.clear();
      setState({ status: "out", ended });
    },
    [queries],
  );

  useEffect(() => {
    connection.whenEnded(() => end(true));
    connection.whenMoved(() => setState((s) => (s.status === "in" ? { ...s, moved: true } : s)));
    // eslint-disable-next-line react-hooks/set-state-in-effect -- asks the server who this is
    void start();
  }, [start, end]);

  const org = state.status === "in" ? state.org : null;
  useEffect(() => {
    if (org) document.documentElement.style.setProperty("--brand", org.brand_colour);
    else document.documentElement.style.removeProperty("--brand");
  }, [org]);

  const value = useMemo<Session>(
    () => ({
      state,
      begin: async (token) => {
        connection.use(token.access_token);
        await load();
      },
      reload: async () => {
        const next = await loadOrg();
        setState((s) => (s.status === "in" ? { ...s, org: next } : s));
      },
      signOut: async () => {
        await unwrap(client.POST("/api/auth/logout"));
        end(false);
      },
      enter: async (orgId) => {
        await unwrap(client.POST("/api/orgs/{org_id}/enter", { params: { path: { org_id: orgId } }, ...HOME }));
        connection.actIn(orgId);
        queries.clear(); // nothing from one client may be shown in another
        const next = await loadOrg();
        setState((s) => (s.status === "in" ? { ...s, org: next, moved: false } : s));
      },
      leave: async () => {
        await unwrap(client.POST("/api/orgs/leave", HOME));
        connection.actIn("");
        queries.clear();
        setState((s) => (s.status === "in" ? { ...s, org: s.me.org, moved: false } : s));
      },
    }),
    [state, load, end, queries],
  );
  return <Context value={value}>{children}</Context>;
}

export function useSession(): Session {
  const value = use(Context);
  if (!value) throw new Error("SessionProvider is missing");
  return value;
}

/** For screens that only exist while signed in. */
export function useMe() {
  const { state } = useSession();
  if (state.status !== "in") throw new Error("Not signed in");
  const { me, org, moved = false } = state;
  return { me, org, moved, away: org.id !== me.org.id, can: (cap: string) => me.capabilities.includes(cap) };
}
