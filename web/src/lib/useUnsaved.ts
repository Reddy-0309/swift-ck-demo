import { useEffect } from "react";
import { useBlocker } from "react-router";
import { useI18n } from "./i18n";

/** Ask before leaving a page with changes that are not saved. */
export function useUnsaved(dirty: boolean) {
  const { t } = useI18n();
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [dirty]);
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (confirm(t("version.leave"))) blocker.proceed();
    else blocker.reset();
  }, [blocker, t]);
}
