import { useMutation } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { In, StateTag } from "@/features/knowledge/parts";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { bodyOf, useScenario, type Attempt, type Body, type Version } from "./data";
import { Editor } from "./Editor";
import { Player } from "./Player";

/** Where a problem is, as the author sees it. A choice is "scene.choice". */
function usePlace(body: Body) {
  const { t } = useI18n();
  return (at: string | null): string => {
    if (!at) return "";
    const [first, second] = at.split(".");
    const rule = body.rules.findIndex((r) => r.key === first);
    if (rule >= 0 && !second) return t("scenarios.ruleN", { n: rule + 1 });
    const at1 = body.scenes.findIndex((x) => x.key === first);
    const scene = t("scenarios.sceneN", { n: at1 + 1 });
    const at2 = body.scenes[at1]?.choices.findIndex((c) => c.key === second) ?? -1;
    return at2 < 0 ? scene : `${scene}, ${t("scenarios.choiceN", { n: at2 + 1 })}`;
  };
}

function Problems({ version }: { version: Version }) {
  const { t } = useI18n();
  const place = usePlace(bodyOf(version));
  if (version.problems.length === 0) return <Notice kind="done">{t("scenarios.noProblems")}</Notice>;
  return (
    <Notice>
      <p className="font-semibold">{t("scenarios.problems")}</p>
      <ul className="ms-5 list-disc">
        {version.problems.map((p, i) => (
          <li key={i}>
            {p.at && `${place(p.at)}: `}
            {named(t, "scenarios.problem", p.code)}
          </li>
        ))}
      </ul>
    </Notice>
  );
}

/** Everything a reviewer approves, in one place: words, ways and cited guidance. */
function ReadOnly({ version }: { version: Version }) {
  const { t } = useI18n();
  const body = bodyOf(version);
  const place = usePlace(body);
  const words = { lang: version.language, dir: direction(version.language) };
  const ruleName = (key: string) => place(key);
  return (
    <Panel title={t("scenarios.content")}>
      <p {...words} className="max-w-prose">
        {body.situation}
      </p>
      <p>{t("scenarios.passAt", { mark: body.pass_mark })}</p>
      <ol className="grid gap-4">
        {body.rules.map((r) => {
          const cited = version.citations.find((c) => c.rule === r.key);
          return (
            <li key={r.key} className="grid gap-1">
              <h3>
                {place(r.key)}: <In language={version.language}>{r.text}</In>
              </h3>
              {r.critical && (
                <p>
                  <Tag kind="strong">{t("scenarios.critical")}</Tag>
                </p>
              )}
              {cited?.text ? (
                <figure className="border-s-4 border-line ps-3">
                  <figcaption className="text-sm text-muted">
                    <In language={version.language}>{cited.guide_title}</In>
                  </figcaption>
                  <blockquote {...words}>{cited.text}</blockquote>
                  {cited.changed && <p className="font-semibold text-danger">{t("scenarios.citedChanged")}</p>}
                </figure>
              ) : (
                <p className="font-semibold text-danger">{t(`scenarios.problem.cited_${cited?.reason ?? "gone"}`)}</p>
              )}
            </li>
          );
        })}
      </ol>
      <ol className="grid gap-4">
        {body.scenes.map((x) => (
          <li key={x.key} className="grid gap-2 border-t border-line pt-4">
            <h3>{place(x.key)}</h3>
            {body.start === x.key && <p className="text-sm text-muted">{t("scenarios.start")}</p>}
            {body.independent_start === x.key && <p className="text-sm text-muted">{t("scenarios.startAlone")}</p>}
            <p {...words}>{x.text}</p>
            {x.hint && (
              <p>
                {t("scenarios.hint")}: <In language={version.language}>{x.hint}</In>
              </p>
            )}
            <ul className="grid gap-3">
              {x.choices.map((c) => (
                <li key={c.key} className="border-s-4 border-line ps-3">
                  <p {...words} className="font-semibold">
                    {c.text}
                  </p>
                  <p {...words}>{c.feedback}</p>
                  <p className="text-sm text-muted">
                    {[
                      c.next ? t("scenarios.leadsTo", { scene: place(c.next) }) : t("scenarios.ends"),
                      ...(c.meets.length ? [t("scenarios.meetsRules", { rules: c.meets.map(ruleName).join(", ") })] : []),
                      ...(c.breaks.length ? [t("scenarios.breaksRules", { rules: c.breaks.map(ruleName).join(", ") })] : []),
                    ].join(". ")}
                  </p>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function TryOut({ version, onClose }: { version: Version; onClose: () => void }) {
  const { t } = useI18n();
  const [mode, setMode] = useState<Attempt["mode"]>("assisted");
  const step = useMutation({
    mutationFn: (choices: string[]) => unwrap(client.POST("/api/scenario-versions/{version_id}/try", { params: { path: { version_id: version.id } }, body: { mode, choices } })),
  });
  const now = step.data;
  const made = step.variables ?? [];
  return (
    <Dialog wide title={t("scenarios.try")} onClose={onClose}>
      <div className="grid gap-4">
        <p>{t("scenarios.tryHelp")}</p>
        <ErrorNotice error={step.error} />
        {now ? (
          <Player attempt={now} busy={step.isPending} linked={false} onChoose={(key) => step.mutate([...made, key])}>
            <div>
              <Button onClick={() => step.reset()}>{t("scenarios.tryAgain")}</Button>
            </div>
          </Player>
        ) : (
          <>
            <SelectField label={t("scenarios.mode")} value={mode} onChange={(e) => setMode(e.target.value as Attempt["mode"])}>
              <option value="assisted">{t("practice.assisted")}</option>
              <option value="independent">{t("practice.independent")}</option>
            </SelectField>
            <div>
              <Button kind="primary" busy={step.isPending} onClick={() => step.mutate([])}>
                {t("scenarios.tryStart")}
              </Button>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}

function Decide({ version }: { version: Version }) {
  const { t } = useI18n();
  const decide = useChange<unknown>();
  const send = (approve: boolean, note: string) => {
    if (decide.isPending) return;
    const body = { approve, note, content_hash: version.content_hash };
    decide.mutate(() => unwrap(client.POST("/api/scenario-versions/{version_id}/decision", { params: { path: { version_id: version.id } }, body })));
  };
  const back = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    send(false, formValues(e.currentTarget)["note"] ?? "");
  };
  return (
    <Panel title={t("scenarios.decide")}>
      <p className="max-w-prose">{t("scenarios.decideHelp")}</p>
      <ErrorNotice error={decide.error} />
      <div>
        <Button kind="primary" busy={decide.isPending} onClick={() => send(true, "")}>
          {t("scenarios.approve")}
        </Button>
      </div>
      <form className="grid gap-3" onSubmit={back}>
        <TextArea name="note" label={t("scenarios.whatChange")} required maxLength={2000} />
        <div>
          <Button type="submit" busy={decide.isPending}>
            {t("scenarios.sendBack")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function VersionView({ version }: { version: Version }) {
  const { t } = useI18n();
  const [trying, setTrying] = useState(false);
  const [sure, setSure] = useState(false);
  const change = useChange<unknown>(() => setSure(false));
  const has = (a: Version["actions"][number]) => version.actions.includes(a);
  const move = (to: "submit" | "recall" | "withdraw") => {
    const sent = { params: { path: { version_id: version.id } }, body: { row_version: version.row_version } };
    change.mutate(() =>
      unwrap(
        to === "submit" ? client.POST("/api/scenario-versions/{version_id}/submit", sent)
        : to === "recall" ? client.POST("/api/scenario-versions/{version_id}/recall", sent)
        : client.POST("/api/scenario-versions/{version_id}/withdraw", sent),
      ),
    );
  };
  return (
    <section aria-label={t("scenarios.versionN", { n: version.number })} className="grid gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2>{t("scenarios.versionN", { n: version.number })}</h2>
        <StateTag state={version.state} />
      </div>
      <p>
        {t("scenarios.by", { names: version.editors.join(", ") })}
        {version.approved_by && ` ${t("scenarios.approvedBy", { name: version.approved_by })}`}
      </p>
      {version.note && <Notice>{t("scenarios.said", { note: version.note })}</Notice>}
      <ErrorNotice error={change.error} />
      {(version.state === "draft" || version.state === "in_review") && <Problems version={version} />}
      <div className="flex flex-wrap gap-3">
        <Button onClick={() => setTrying(true)}>{t("scenarios.try")}</Button>
        {has("submit") && (
          <Button kind="primary" busy={change.isPending} disabled={version.problems.length > 0} onClick={() => move("submit")}>
            {t("scenarios.submit")}
          </Button>
        )}
        {has("recall") && (
          <Button busy={change.isPending} onClick={() => move("recall")}>
            {t("scenarios.recall")}
          </Button>
        )}
        {has("withdraw") && <Button onClick={() => setSure(true)}>{t("scenarios.withdraw")}</Button>}
      </div>
      {trying && <TryOut version={version} onClose={() => setTrying(false)} />}
      {sure && (
        <Dialog title={t("scenarios.withdraw")} onClose={() => setSure(false)}>
          <div className="grid gap-4">
            <p>{t("scenarios.withdrawSure")}</p>
            <div>
              <Button kind="danger" busy={change.isPending} onClick={() => move("withdraw")}>
                {t("scenarios.withdraw")}
              </Button>
            </div>
          </div>
        </Dialog>
      )}
      {has("decide") && <Decide version={version} />}
      {has("edit") ? <Editor key={version.id} version={version} /> : <ReadOnly version={version} />}
    </section>
  );
}

export function Component() {
  const { scenarioId = "" } = useParams();
  const { t } = useI18n();
  const { can } = useMe();
  const scenario = useScenario(scenarioId);
  const draft = useChange<unknown>();
  const now = scenario.data;
  const shown = now?.open ?? now?.live;
  return (
    <Page title={shown?.title ?? t("nav.scenarios")} language={shown?.language} actions={<Link to="/scenarios" className="btn">{t("scenarios.all")}</Link>}>
      {scenario.error && <ErrorNotice error={scenario.error} onRetry={() => void scenario.refetch()} />}
      {scenario.isPending && <Loading />}
      {now?.paused && <Notice kind="error">{t("scenarios.pausedHelp")}</Notice>}
      <ErrorNotice error={draft.error} />
      {now?.may_start_draft && can("scenario.manage") && (
        <div>
          <Button busy={draft.isPending} onClick={() => draft.mutate(() => unwrap(client.POST("/api/scenarios/{scenario_id}/versions", { params: { path: { scenario_id: now.id } } })))}>
            {t("scenarios.newVersion")}
          </Button>
        </div>
      )}
      {now && !shown && <Notice>{t("scenarios.stopped")}</Notice>}
      {now?.open && <VersionView version={now.open} />}
      {now?.live && <VersionView version={now.live} />}
    </Page>
  );
}
