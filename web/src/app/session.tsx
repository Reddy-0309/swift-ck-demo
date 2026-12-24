import { useQueryClient } from "@tanstack/react-query";
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { forget, load as loadCopy, settle, sync } from "@/features/field/copy";
import { ApiError, client, HOME, refresh, session as connection, unwrap, type Me, type Org, type Schemas } from "@/lib/api";
import { isLanguage, useI18n } from "@/lib/i18n";
import { vault } from "@/lib/vault";

type State =
  | { status: "loading" }
  | { status: "error"; error: unknown }
  /** The service cannot be reached, but there is a copy on this phone. */
  | { status: "offline" }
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
  retry: () => void;
}

const Context = createContext<Session | null>(null);

/** Somebody signed out without a connection. The service hears of it at the next one. */
async function sayGoodbye(): Promise<void> {
  if (!(await vault.left())) return;
  await unwrap(client.POST("/api/auth/logout"));
  await vault.setLeft(false);
}

const RENEW_EVERY = 15 * 60_000;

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
    void settle(me);
  }, [setLanguage]);

  const start = useCallback(async () => {
    try {
      await sayGoodbye();
      if (await refresh()) await load();
      else {
        await forget(); // signed out elsewhere, or a phone that somebody reported as lost
        setState({ status: "out", ended: false });
      }
    } catch (error) {
      const left = await vault.left();
      const copy = left ? null : await loadCopy();
      if (copy && isLanguage(copy.uiLanguage)) setLanguage(copy.uiLanguage);
      setState(left ? { status: "out", ended: false } : copy ? { status: "offline" } : { status: "error", error });
    }
  }, [load, setLanguage]);

  const end = useCallback(
    (ended: boolean) => {
      connection.clear();
      queries.clear();
      void forget();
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

  const { status } = state;
  useEffect(() => {
    const again = () => {
      if (status === "in") void sync();
      else if (status === "offline") void start();
      else void sayGoodbye().catch(() => undefined);
    };
    const id = setInterval(again, RENEW_EVERY);
    addEventListener("online", again);
    return () => {
      clearInterval(id);
      removeEventListener("online", again);
    };
  }, [status, start]);

  const value = useMemo<Session>(
    () => ({
      state,
      begin: async (token) => {
        await vault.setLeft(false); // the new cookie has replaced the old one
        connection.use(token.access_token);
        await load();
      },
      reload: async () => {
        const next = await loadOrg();
        setState((s) => (s.status === "in" ? { ...s, org: next } : s));
      },
      signOut: async () => {
        await forget(); // first, so that it is gone whatever happens next
        try {
          await unwrap(client.POST("/api/auth/logout"));
        } catch (error) {
          if (!(error instanceof ApiError) || !["offline", "unavailable"].includes(error.code)) throw error;
          await vault.setLeft(true);
        }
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
      retry: () => void start(),
    }),
    [state, load, end, queries, start],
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
