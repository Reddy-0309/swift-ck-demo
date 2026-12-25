import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";

type Item = Schemas["CheckOut"];
const STATES = ["pass", "fail", "not_applicable"] as const;

function CheckDialog({ buildId, item, onClose }: { buildId: string; item: Item; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    if (save.isPending) return;
    save.mutate(async () => {
      const evidence_id = file instanceof File && file.size ? await upload("review", file) : null;
      const body = { state: STATES.find((s) => s === v["state"]) ?? ("fail" as const), evidence: v["evidence"] ?? "", evidence_id };
      return unwrap(client.PUT("/api/builds/{build_id}/release/{code}", { params: { path: { build_id: buildId, code: item.code } }, body }));
    });
  };
  return (
    <Dialog title={named(t, "check", item.code)} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>{named(t, "checkHelp", item.code)}</p>
        <ErrorNotice error={save.error} />
        <SelectField name="state" label={t("release.result")} defaultValue={item.state ?? ""} required>
          <option value="">{t("intake.choose")}</option>
          {STATES.map((s) => (
            <option key={s} value={s}>
              {t(`checkState.${s}`)}
            </option>
          ))}
        </SelectField>
        <TextArea name="evidence" label={t("release.evidence")} hint={t("release.evidenceHint")} defaultValue={item.evidence} required maxLength={2000} />
        <TextField name="file" type="file" accept=".pdf,.png,.jpg,.jpeg" label={t("release.file")} />
        {save.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { buildId = "" } = useParams();
  const key = useKeys();
  const params = { path: { build_id: buildId } };
  const found = useQuery({ queryKey: key("release", buildId), queryFn: ({ signal }) => unwrap(client.GET("/api/builds/{build_id}/release", { params, signal })) });
  const [open, setOpen] = useState<Item | null>(null);
  const [note, setNote] = useState("");
  const sign = useChange<unknown>();
  const r = found.data;
  if (!r) {
    return (
      <Page title={t("release.title")}>
        {found.error ? <ErrorNotice error={found.error} onRetry={() => void found.refetch()} /> : <Loading />}
      </Page>
    );
  }
  const decide = (decision: "approved" | "changes") =>
    sign.mutate(() => unwrap(client.POST("/api/builds/{build_id}/release", { params, body: { decision, note } })));
  const left = r.checks.filter((c) => c.state !== "pass" && c.state !== "not_applicable").length;
  return (
    <Page title={t("release.title")}>
      <p className="flex flex-wrap gap-4">
        <Link to={`/builds/${r.build_id}`}>{t("builds.number", { n: r.number })}</Link>
        <Link to={`/projects/${r.project_id}/items/${r.deliverable_id}/tests`}>{t("quality.title")}</Link>
        <span>
          {t("builds.fingerprint")} <bdi className="font-semibold">{r.fingerprint}</bdi>
        </span>
      </p>
      {!r.newest && <Notice kind="error">{t("release.old")}</Notice>}
      {r.sign_offs.map((s, i) => (
        <Notice key={i} kind={s.decision === "approved" ? "done" : "error"}>
          <p>
            {named(t, "decision", `release_${s.decision}`)}. {t("projects.savedBy", { by: s.by ?? t("audit.system"), when: dateTime(s.at, "en") })}
          </p>
          {s.note && <p>{s.note}</p>}
        </Notice>
      ))}
      <Panel title={t("release.checks")}>
        <p>{left ? t("release.left", { n: left }) : t("release.allDone")}</p>
        <ul className="divide-y divide-line">
          {r.checks.map((c) => (
            <li key={c.code} className="grid gap-1 py-3 sm:grid-cols-[1fr_auto] sm:items-center sm:gap-4">
              <div>
                <p className="flex flex-wrap items-center gap-2">
                  <strong>{named(t, "check", c.code)}</strong>
                  <Tag kind={c.state === "fail" ? "bad" : c.state ? "good" : "strong"}>{c.state ? named(t, "checkState", c.state) : t("checkState.open")}</Tag>
                  {c.automatic && <Tag>{t("release.automatic")}</Tag>}
                </p>
                <p className={c.evidence ? "" : "text-muted"}>{c.evidence || named(t, "checkHelp", c.code)}</p>
                {c.evidence_url && (
                  <p>
                    <a href={c.evidence_url}>{t("release.openFile")}</a>
                  </p>
                )}
                {c.by && c.at && <p className="text-sm text-muted">{t("projects.savedBy", { by: c.by, when: dateTime(c.at, "en") })}</p>}
              </div>
              {!c.automatic && r.may_sign && (
                <Button aria-label={t(c.state ? "tasks.changeNamed" : "release.doNamed", { name: named(t, "check", c.code) })} onClick={() => setOpen(c)}>
                  {t(c.state ? "tasks.change" : "release.do")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      </Panel>
      {can("qa.signoff") && !r.may_sign && r.newest && <Notice>{t("release.notYou")}</Notice>}
      {r.may_sign && (
        <Panel title={t("release.sign")}>
          <p className="max-w-prose">{t("release.signHelp")}</p>
          <ErrorNotice error={sign.error} />
          <TextArea label={t("release.note")} hint={t("release.noteHint")} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
          <div className="flex flex-wrap gap-3">
            <Button kind="primary" busy={sign.isPending} disabled={!r.ready} onClick={() => decide("approved")}>
              {t("release.approve")}
            </Button>
            <Button busy={sign.isPending} disabled={!note.trim()} onClick={() => decide("changes")}>
              {t("release.refuse")}
            </Button>
          </div>
        </Panel>
      )}
      {open && <CheckDialog buildId={r.build_id} item={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}
