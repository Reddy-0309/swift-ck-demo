import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { ErrorNotice, Loading, Notice } from "@/design/ui";
import { ApiError, client, unwrap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { AuthFrame } from "./Frame";
import { enter, SecondStep, type Next } from "./SecondStep";

/** Opens the session once, with the cookie that only this browser has. The address holds no secret. */
function useFinish(go: () => Promise<Next | null>) {
  const [next, setNext] = useState<Next | null>(null);
  const finish = useMutation({ mutationFn: async () => setNext(await go()) });
  const started = useRef(false);
  const { mutate } = finish;
  return {
    next,
    back: () => setNext(null),
    error: finish.error,
    start: () => {
      if (started.current) return;
      started.current = true;
      mutate();
    },
  };
}

/** Where the browser comes back to from the organisation's sign-in page. */
export function SsoReturn() {
  const { t } = useI18n();
  const { begin } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const problem = params.get("problem");
  const result = params.get("result");
  const finish = useFinish(async () => {
    const next = await enter(await unwrap(client.POST("/api/sso/finish")), begin);
    if (!next) await navigate("/", { replace: true });
    return next;
  });
  const { start } = finish;
  const signingIn = !problem && result === "sign_in";
  useEffect(() => {
    if (signingIn) start();
  });
  if (finish.next) return <SecondStep next={finish.next} onBack={finish.back} onDone={() => void navigate("/", { replace: true })} />;
  const error = problem ? new ApiError(problem, t("error.provider_refused"), 0, "") : finish.error;
  return (
    <AuthFrame title={t("sso.title")}>
      <ErrorNotice error={error} />
      {signingIn && !error && <Loading />}
      {!error && result === "link" && <Notice kind="done">{t("sso.linked")}</Notice>}
      {!error && result === "confirm" && <Notice kind="done">{t("sso.confirmed")}</Notice>}
      {(error ?? !signingIn) && (
        <Link className="inline-flex min-h-11 items-center" to={!error && result === "link" ? "/account" : "/"}>
          {t(error ? "code.back" : "app.goHome")}
        </Link>
      )}
    </AuthFrame>
  );
}

/** Where a launch from another learning system arrives. */
export function LtiReturn() {
  const { t } = useI18n();
  const { begin } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const problem = params.get("problem");
  const course = useRef("");
  const open = () => navigate(`/learn/${course.current}`, { replace: true });
  const finish = useFinish(async () => {
    const reply = await unwrap(client.POST("/api/lti/finish"));
    course.current = reply.course_id;
    const next = await enter(reply.sign_in, begin);
    if (!next) await open();
    return next;
  });
  const { start } = finish;
  useEffect(() => {
    if (!problem) start();
  });
  if (finish.next) return <SecondStep next={finish.next} onBack={finish.back} onDone={() => void open()} />;
  const code = problem ?? (finish.error instanceof ApiError ? finish.error.code : "");
  return (
    <AuthFrame title={t("lti.title")}>
      {code || finish.error ? (
        <Notice kind="error">
          <p>
            {t("lti.failed")} <bdi className="font-semibold">{code || "unknown"}</bdi>
          </p>
        </Notice>
      ) : (
        <Loading />
      )}
    </AuthFrame>
  );
}
