import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { Isolated, LanguageName } from "@/features/knowledge/parts";
import { useRights } from "@/features/knowledge/Rights";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { formValues, ticked } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { useVoice } from "./data";

type Voice = Schemas["VoiceOut"];
type Listen = Voice["listen_for"][number];
/** The same words that the service compares. */
const token = (x: Listen) => (x.kind === "words" || x.kind === "hazard" ? x.kind : `${x.kind}:${x.text}`);

function RecordDialog({ item, onClose }: { item: Voice; onClose: () => void }) {
  const { t } = useI18n();
  const rights = useRights();
  const [synthetic, setSynthetic] = useState(false);
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    if (!(file instanceof File) || save.isPending) return;
    save.mutate(async () => {
      const body = { upload_id: await upload("audio", file), rights_id: v["rights"] ?? "", voice: v["voice"] ?? "", synthetic, row_version: item.row_version };
      return unwrap(client.PUT("/api/voice-items/{item_id}/recording", { params: { path: { item_id: item.id } }, body }));
    });
  };
  const records = rights.data?.filter((r) => synthetic || r.kind === "voice_release");
  return (
    <Dialog title={t("voice.record")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <Words item={item} />
        <ErrorNotice error={save.error ?? rights.error} />
        <TextField name="file" type="file" accept=".mp3,.wav,.m4a,.ogg" label={t("studio.file")} required />
        <TextField name="voice" label={t("voice.who")} required maxLength={200} />
        <Check label={t("voice.synthetic")} hint={t("voice.syntheticHint")} checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} />
        <SelectField name="rights" label={t("voice.rights")} hint={t(synthetic ? "voice.licenceHint" : "voice.releaseHint")} required>
          <option value="">{t("intake.choose")}</option>
          {records?.map((r) => (
            <option key={r.id} value={r.id}>
              {r.title}, {r.holder}
            </option>
          ))}
        </SelectField>
        {save.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("voice.record")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Words({ item }: { item: Voice }) {
  return (
    <p lang={item.language} dir={direction(item.language)} className="border-s-4 border-control ps-3 text-lg">
      <Isolated text={item.text} language={item.language} />
    </p>
  );
}

function ListenDialog({ item, onClose }: { item: Voice; onClose: () => void }) {
  const { t } = useI18n();
  const [heard, setHeard] = useState<string[]>([]);
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const ok = (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "ok";
    const body = { ok, heard, note: formValues(e.currentTarget)["note"] ?? "", row_version: item.row_version };
    if (!save.isPending) save.mutate(() => unwrap(client.PUT("/api/voice-items/{item_id}/check", { params: { path: { item_id: item.id } }, body })));
  };
  const all = item.listen_for.map(token);
  return (
    <Dialog title={t("voice.check")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <Words item={item} />
        {/* The words are printed above it. */}
        {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
        {item.url && <audio controls src={item.url} className="w-full" aria-label={t("voice.recording")} />}
        <ErrorNotice error={save.error} />
        <fieldset onChange={(e) => setHeard(ticked(e.currentTarget.closest("form") ?? document.createElement("form"), "heard"))}>
          <legend className="font-semibold">{t("voice.heard")}</legend>
          {item.listen_for.map((x) => (
            <Check
              key={token(x)}
              name="heard"
              value={token(x)}
              label={
                x.kind === "words" || x.kind === "hazard" ? (
                  t(`listen.${x.kind}`)
                ) : (
                  <>
                    {t(`listen.${x.kind}`)} <bdi className="font-semibold">{x.text}</bdi>
                  </>
                )
              }
            />
          ))}
        </fieldset>
        <TextArea name="note" label={t("voice.wrong")} maxLength={1000} />
        <div className="flex flex-wrap gap-3">
          <Button type="submit" value="ok" kind="primary" busy={save.isPending} disabled={all.some((x) => !heard.includes(x))}>
            {t("voice.good")}
          </Button>
          <Button type="submit" value="bad" busy={save.isPending}>
            {t("voice.again")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

const STATES = ["queued", "recorded", "checked", "rejected"] as const;

export function VoiceQueue() {
  const { t } = useI18n();
  const { can } = useMe();
  const list = useVoice();
  const [state, setState] = useState("");
  const [open, setOpen] = useState<{ what: "record" | "check"; item: Voice } | null>(null);
  const shown = list.data?.filter((x) => !state || x.state === state) ?? [];
  return (
    <Panel title={t("loc.voice")}>
      <p className="max-w-prose">{t("voice.help")}</p>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("voice.none")}</Notice>}
      {list.data && list.data.length > 0 && (
        <div className="max-w-60">
          <SelectField label={t("loc.show")} value={state} onChange={(e) => setState(e.target.value)}>
            <option value="">{t("loc.all")}</option>
            {STATES.map((s) => (
              <option key={s} value={s}>
                {t(`voiceState.${s}`)}
              </option>
            ))}
          </SelectField>
        </div>
      )}
      <ul className="divide-y divide-line">
        {shown.slice(0, 200).map((x) => (
          <li key={x.id} className="grid gap-2 py-4">
            <Words item={x} />
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <Tag kind={x.state === "checked" ? "good" : x.state === "rejected" ? "bad" : "strong"}>{named(t, "voiceState", x.state)}</Tag>
              {x.outdated && <Tag kind="bad">{t("voice.outdated")}</Tag>}
              {x.synthetic && <Tag>{t("voice.synthetic")}</Tag>}
              <span className="text-muted">
                {x.table}, <LanguageName code={x.language} />
                {x.voice && `, ${x.voice}`}
              </span>
            </p>
            {x.note && <Notice kind="error">{x.note}</Notice>}
            <div className="flex flex-wrap gap-2">
              {can("media.produce") && !x.outdated && x.state !== "checked" && (
                <Button aria-label={t(x.state === "queued" ? "voice.recordNamed" : "voice.replaceNamed", { text: x.text.slice(0, 60) })} onClick={() => setOpen({ what: "record", item: x })}>
                  {t(x.state === "queued" ? "voice.record" : "voice.replace")}
                </Button>
              )}
              {can("language.approve") && !x.outdated && x.may_check && (
                <Button kind="primary" aria-label={t("voice.checkNamed", { text: x.text.slice(0, 60) })} onClick={() => setOpen({ what: "check", item: x })}>
                  {t("voice.check")}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {shown.length > 200 && <p>{t("courses.more", { n: shown.length - 200 })}</p>}
      {open?.what === "record" && <RecordDialog item={open.item} onClose={() => setOpen(null)} />}
      {open?.what === "check" && <ListenDialog item={open.item} onClose={() => setOpen(null)} />}
    </Panel>
  );
}
