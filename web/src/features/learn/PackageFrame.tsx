import { useMutation } from "@tanstack/react-query";
import { Maximize } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button, ErrorNotice, Loading, Notice, Panel } from "@/design/ui";
import { ApiError, client, unwrap, type Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { StepStatus, useProgress, useProgressOnLeave, type Content, type StepPath } from "./parts";

type Launch = Schemas["LaunchOut"];
type Said = "ready" | "saved" | "offline" | "finished" | "closed";
const SAID: readonly string[] = ["ready", "saved", "offline", "finished", "closed"];
const BEAT_MS = 60_000;

/**
 * An uploaded package on its own origin. It can only send one of five words to this page, and even
 * those decide nothing: what counts as done comes from the service.
 */
export function PackageView({ launch, onDone }: { launch: Launch; onDone?: () => void }) {
  const { t } = useI18n();
  const frame = useRef<HTMLIFrameElement>(null);
  const [said, setSaid] = useState<Said | null>(null);
  const finished = useRef(onDone);
  useEffect(() => {
    finished.current = onDone;
  }, [onDone]);

  useEffect(() => {
    const origin = new URL(launch.url).origin;
    const params = { path: { launch_id: launch.id } };
    let was = false;
    const beat = () =>
      unwrap(client.POST("/api/launches/{launch_id}/beat", { params }))
        .then(({ done }) => {
          if (done && !was) finished.current?.();
          was = done;
        })
        .catch((e: unknown) => {
          if (e instanceof ApiError && (e.status === 409 || e.status === 404)) setSaid("closed");
        });
    const hear = (e: MessageEvent<unknown>) => {
      if (e.origin !== origin || e.source !== frame.current?.contentWindow) return;
      const word = (e.data as { swift?: unknown } | null)?.swift;
      if (typeof word !== "string" || !SAID.includes(word)) return;
      setSaid(word as Said);
      if (word === "saved") void beat();
    };
    addEventListener("message", hear);
    const timer = setInterval(() => void beat(), BEAT_MS);
    return () => {
      removeEventListener("message", hear);
      clearInterval(timer);
    };
  }, [launch]);

  return (
    <div className="grid gap-3">
      {said === null && <Loading />}
      {said === "offline" && <Notice kind="error">{t("package.offline")}</Notice>}
      {said === "closed" && <Notice kind="error">{t("package.closed")}</Notice>}
      {said === "finished" && <Notice>{t("package.finished")}</Notice>}
      {said !== "closed" && (
        <>
          <iframe
            ref={frame}
            src={launch.url}
            title={t("kind.package")}
            allow="fullscreen; autoplay"
            referrerPolicy="no-referrer"
            sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-modals allow-downloads"
            className="package h-[75dvh] min-h-96 w-full rounded-md border border-control bg-surface"
          />
          {document.fullscreenEnabled && (
            <div>
              <Button onClick={() => void frame.current?.requestFullscreen()}>
                <Maximize aria-hidden className="size-5" />
                {t("package.full")}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function PackageFrame({ content, path }: { content: Content; path: StepPath }) {
  const { t } = useI18n();
  const progress = useProgress();
  useProgressOnLeave();
  const open = useMutation({
    mutationFn: (fresh: boolean) =>
      unwrap(client.POST("/api/learn/courses/{course_id}/steps/{step_id}/launch", { params: { path }, body: { fresh } })),
  });
  const items = content.package ?? [];
  return (
    <Panel>
      <ErrorNotice error={open.error} />
      {open.data ? (
        <PackageView key={open.data.id} launch={open.data} onDone={() => void progress()} />
      ) : (
        <>
          {items.length > 1 && (
            <ul className="divide-y divide-line">
              {items.map((x, i) => (
                <li key={i} className="flex flex-wrap justify-between gap-x-6 py-2">
                  <span>{x.title}</span>
                  <StepStatus status={x.completed ? "done" : "open"} />
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap gap-3">
            <Button kind="primary" busy={open.isPending} onClick={() => open.mutate(false)}>
              {t("package.open")}
            </Button>
            {items.length > 0 && (
              <Button busy={open.isPending} onClick={() => open.mutate(true)}>
                {t("package.fresh")}
              </Button>
            )}
          </div>
        </>
      )}
    </Panel>
  );
}
