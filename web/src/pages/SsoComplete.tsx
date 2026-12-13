import { useEffect, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { isWorker, useSession } from "../app/session";
import { ErrorNotice } from "../ui/kit";

/** Where the organisation's login sends people back to. The token arrives after the # so it never reaches a server log. */
export default function SsoComplete() {
  const { adopt, user } = useSession();
  const [error, setError] = useState<Error | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const token = new URLSearchParams(window.location.hash.replace(/^#/, "")).get("token");
    window.history.replaceState(null, "", window.location.pathname);
    if (!token) {
      setError(new Error("The sign-in did not finish. Please try again."));
      return;
    }
    adopt(token).catch((e: unknown) => setError(e instanceof Error ? e : new Error("Could not sign you in.")));
  }, [adopt]);

  if (user) return <Navigate to={isWorker(user) ? "/field" : "/"} replace />;
  return (
    <main className="signin-main" style={{ maxWidth: 480, margin: "64px auto", padding: 16 }}>
      <h1 style={{ fontSize: "1.25rem" }}>Signing you in…</h1>
      <div role="status">{!error && <p className="muted">One moment.</p>}</div>
      <ErrorNotice error={error} />
      {error && <Link to="/signin">Back to sign in</Link>}
    </main>
  );
}
