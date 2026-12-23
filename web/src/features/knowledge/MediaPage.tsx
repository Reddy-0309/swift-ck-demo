import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type SyntheticEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, SelectField, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { languageName, named, type Media, type Version } from "@/lib/content";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { useChange, useGuide, useKeys, useVersion } from "./data";
import { In, Isolated, LanguageName, StateTag } from "./parts";
import { useRights, useTemplates } from "./Rights";

type Kind = Schemas["MediaNew"]["kind"];
const KINDS = ["slides", "audio", "diagram"] as const satisfies readonly Kind[];

function Script({ versionId, language }: { versionId: string; language: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const script = useQuery({
    queryKey: key("script", versionId, language),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/versions/{version_id}/script", { params: { path: { version_id: versionId }, query: { language } }, signal })),
  });
  return (
    <section className="grid gap-2 rounded-md border border-line p-3">
      <h3 className="font-semibold">{t("media.script")}</h3>
      <p className="text-sm text-muted">{t("media.scriptHelp")}</p>
      {script.error && <ErrorNotice error={script.error} onRetry={() => void script.refetch()} />}
      {script.isPending && <Loading />}
      {script.data && (
        <div lang={language} dir={direction(language)}>
          <p className="font-bold">{script.data.title}</p>
          <ol className="ms-5 list-decimal">
            {script.data.lines.map((l) => (
              <li key={l.key}>
                {l.label && <strong>{l.label}: </strong>}
                <Isolated text={l.text} language={language} />
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}

interface LabelDraft {
  id: number;
  x: number;
  y: number;
  text: string;
  block: string;
}

/** Labels are placed with a click or by typing the position, so a mouse is not needed. */
function Labels({ file, version, labels, onChange }: { file: File; version: Version; labels: LabelDraft[]; onChange: (labels: LabelDraft[]) => void }) {
  const { t } = useI18n();
  const [url, setUrl] = useState("");
  useEffect(() => {
    // The page policy allows data: pictures but not blob: ones.
    const reader = new FileReader();
    reader.onload = () => setUrl(typeof reader.result === "string" ? reader.result : "");
    reader.readAsDataURL(file);
    return () => reader.abort();
  }, [file]);
  const add = (x = 50, y = 50) => onChange([...labels, { id: Math.max(0, ...labels.map((l) => l.id)) + 1, x, y, text: "", block: "" }]);
  const edit = (id: number, part: Partial<LabelDraft>) => onChange(labels.map((l) => (l.id === id ? { ...l, ...part } : l)));
  const percent = (value: string) => Math.min(100, Math.max(0, Math.round(Number(value) || 0)));
  return (
    <fieldset className="grid gap-3">
      <legend className="font-semibold">{t("media.labels")}</legend>
      <p className="text-sm text-muted">{t("media.labelsHelp")}</p>
      {url && (
        // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- the button and the number fields below do the same
        <div
          className="relative border border-line"
          onClick={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            add(percent(String(((e.clientX - box.left) / box.width) * 100)), percent(String(((e.clientY - box.top) / box.height) * 100)));
          }}
        >
          <img src={url} alt="" className="block w-full" />
          <Pins labels={labels.map((l) => ({ x: l.x / 100, y: l.y / 100 }))} />
        </div>
      )}
      {labels.map((l, i) => {
        const number = i + 1;
        return (
          <div key={l.id} className="grid grid-cols-2 items-end gap-2 border-b border-line pb-3">
            <div className="col-span-2">
              <TextField label={t("media.label", { number })} value={l.text} maxLength={120} required onChange={(e) => edit(l.id, { text: e.target.value })} />
            </div>
            <TextField type="number" min={0} max={100} label={t("media.labelX", { number })} value={l.x} onChange={(e) => edit(l.id, { x: percent(e.target.value) })} />
            <TextField type="number" min={0} max={100} label={t("media.labelY", { number })} value={l.y} onChange={(e) => edit(l.id, { y: percent(e.target.value) })} />
            <SelectField label={t("media.labelAbout", { number })} value={l.block} onChange={(e) => edit(l.id, { block: e.target.value })}>
              <option value="">{t("media.labelAny")}</option>
              {version.blocks.map((b, n) => (
                <option key={b.key} value={b.key}>
                  {n + 1}: {b.text.slice(0, 60)}
                </option>
              ))}
            </SelectField>
            <Button onClick={() => onChange(labels.filter((x) => x.id !== l.id))}>{t("media.removeLabel", { number })}</Button>
          </div>
        );
      })}
      <div>
        <Button onClick={() => add()}>{t("media.addLabel")}</Button>
      </div>
    </fieldset>
  );
}

/** Numbered dots. The words are in a list beside the picture, where they can grow and wrap. */
function Pins({ labels }: { labels: { x: number; y: number }[] }) {
  return (
    <svg aria-hidden className="absolute inset-0 size-full overflow-visible">
      {labels.map((l, i) => (
        <g key={i}>
          <circle cx={`${l.x * 100}%`} cy={`${l.y * 100}%`} r="13" fill="var(--ink)" stroke="#fff" strokeWidth="2" />
          <text x={`${l.x * 100}%`} y={`${l.y * 100}%`} dy="0.35em" textAnchor="middle" fill="#fff" fontSize="14" fontWeight="700">
            {i + 1}
          </text>
        </g>
      ))}
    </svg>
  );
}

function AddMedia({ version, onClose }: { version: Version; onClose: () => void }) {
  const { t } = useI18n();
  const [kind, setKind] = useState<Kind>("slides");
  const languages = [version.language, ...version.translations.filter((x) => x.state === "approved").map((x) => x.language)];
  const [language, setLanguage] = useState(version.language);
  const [file, setFile] = useState<File | null>(null);
  const [labels, setLabels] = useState<LabelDraft[]>([]);
  const rights = useRights();
  const templates = useTemplates();
  const add = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (add.isPending) return;
    const v = formValues(e.currentTarget);
    add.mutate(async () =>
      unwrap(
        client.POST("/api/media", {
          body: {
            version_id: version.id,
            language,
            kind,
            title: v["title"] ?? "",
            rights_id: v["rights"] ?? "",
            template_id: (kind === "slides" && v["template"]) || null,
            upload_id: kind !== "slides" && file ? await upload(kind === "audio" ? "audio" : "image", file) : null,
            labels: kind === "diagram" ? labels.map((l) => ({ x: l.x / 100, y: l.y / 100, text: l.text, block_key: l.block || null })) : [],
          },
        }),
      ),
    );
  };
  return (
    <Dialog wide title={t("media.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error ?? rights.error} />
        <SelectField label={t("media.kind")} value={kind} onChange={(e) => {
          setKind(KINDS.find((k) => k === e.target.value) ?? "slides");
          setFile(null);
        }}>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {t(`media.kind.${k}`)}
            </option>
          ))}
        </SelectField>
        {languages.length > 1 && (
          <SelectField label={t("media.language")} value={language} onChange={(e) => setLanguage(e.target.value)}>
            {languages.map((code) => (
              <option key={code} value={code} lang={code}>
                {languageName(code)}
              </option>
            ))}
          </SelectField>
        )}
        <TextField name="title" label={t("media.name")} maxLength={300} required />
        {rights.data?.length === 0 ? (
          <Notice kind="error">
            {t("media.noRights")} <Link to="/rights">{t("rights.title")}</Link>
          </Notice>
        ) : (
          <SelectField name="rights" label={t("media.rights")} hint={t("media.rightsHint")} required>
            {rights.data?.map((r) => (
              <option key={r.id} value={r.id}>
                {r.title}, {r.holder}
              </option>
            ))}
          </SelectField>
        )}
        {kind === "slides" && (
          <>
            <p>{t("media.slidesHelp")}</p>
            <SelectField name="template" label={t("media.template")}>
              <option value="">{t("media.noTemplate")}</option>
              {templates.data?.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </SelectField>
          </>
        )}
        {kind === "audio" && <Script versionId={version.id} language={language} />}
        {kind !== "slides" && (
          <TextField
            key={kind}
            type="file"
            label={t(kind === "audio" ? "media.audioFile" : "media.image")}
            accept={kind === "audio" ? ".mp3,.wav,.m4a,.ogg" : ".png,.jpg,.jpeg,.webp"}
            required
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        )}
        {kind === "diagram" && file && <Labels file={file} version={version} labels={labels} onChange={setLabels} />}
        {add.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={add.isPending} disabled={!rights.data?.length}>
            {t("media.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Item({ media, version }: { media: Media; version: Version }) {
  const { t } = useI18n();
  const { can } = useMe();
  const change = useChange<Media>();
  const [heard, setHeard] = useState(false);
  const params = { path: { media_id: media.id } };
  const body = { row_version: media.row_version };
  const waiting = media.state === "draft";
  const unheard = waiting && media.kind === "audio" && !media.checked_at;
  const live = !["withdrawn", "stale", "failed"].includes(media.state);
  return (
    <li className="grid gap-3 rounded-lg border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base">
          <In language={media.language}>{media.title}</In>
        </h2>
        <StateTag state={media.state} />
        <span className="text-muted">
          {named(t, "media.kind", media.kind)}, <LanguageName code={media.language} />, {t("guides.version", { number: version.number }).toLowerCase()}
        </span>
      </div>
      {media.reason && <p>{named(t, "media.reason", media.reason)}</p>}
      {media.rights_expired && <Notice kind="error">{t("media.expired")}</Notice>}
      {media.url && media.kind === "audio" && (
        // eslint-disable-next-line jsx-a11y/media-has-caption -- the script beside it has the same words
        <audio controls preload="none" src={media.url} className="w-full" aria-label={media.title} />
      )}
      {media.url && media.kind === "diagram" && (
        <figure className="grid gap-2">
          <div className="relative max-w-xl">
            <img src={media.url} alt={media.title} className="block w-full" />
            <Pins labels={media.labels} />
          </div>
          <figcaption>
            <ol lang={media.language} dir={direction(media.language)} className="ms-5 list-decimal">
              {media.labels.map((l, i) => (
                <li key={i}>
                  <Isolated text={l.text} language={media.language} />
                </li>
              ))}
            </ol>
          </figcaption>
        </figure>
      )}
      {unheard && <Script versionId={media.version_id} language={media.language} />}
      {waiting && media.mine && <p>{t("media.mine")}</p>}
      {unheard && !can("language.approve") && <p>{t("media.needsListening")}</p>}
      <ErrorNotice error={change.error} />
      <div className="flex flex-wrap items-center gap-2">
        {media.url && media.kind === "slides" && (
          <a className="btn" href={media.url}>
            {t("media.download")}
          </a>
        )}
        {unheard && !media.mine && can("language.approve") && (
          <>
            <Check label={t("media.listen")} checked={heard} onChange={(e) => setHeard(e.target.checked)} />
            <Button kind="primary" disabled={!heard} busy={change.isPending} onClick={() => change.mutate(() => unwrap(client.POST("/api/media/{media_id}/listened", { params, body })))}>
              {t("app.save")}
            </Button>
          </>
        )}
        {waiting && !unheard && !media.mine && can("media.approve") && (
          <Button kind="primary" busy={change.isPending} onClick={() => change.mutate(() => unwrap(client.POST("/api/media/{media_id}/approve", { params, body })))}>
            {t("media.approve")}
          </Button>
        )}
        {media.state === "minor_revision_pending" && can("media.produce") && (
          <Button busy={change.isPending} onClick={() => change.mutate(() => unwrap(client.POST("/api/media/{media_id}/keep", { params, body })))}>
            {t("media.keep")}
          </Button>
        )}
        {live && (can("media.produce") || can("media.approve")) && (
          <Button kind="danger" busy={change.isPending} onClick={() => confirm(t("media.withdrawSure")) && change.mutate(() => unwrap(client.POST("/api/media/{media_id}/withdraw", { params })))}>
            {t("media.withdraw")}
          </Button>
        )}
      </div>
    </li>
  );
}

function View({ version, guideId }: { version: Version; guideId: string }) {
  const { t } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const [adding, setAdding] = useState(false);
  const list = useQuery({
    queryKey: key("media", guideId),
    queryFn: ({ signal }) => unwrap(client.GET("/api/guides/{guide_id}/media", { params: { path: { guide_id: guideId } }, signal })),
    refetchInterval: (q) => (q.state.data?.some((m) => m.state === "building") ? 1500 : false),
    staleTime: 4 * 60_000,
  });
  const ready = version.state === "published";
  return (
    <Page
      title={t("media.title", { title: version.title })}
      actions={
        <div className="flex flex-wrap gap-2">
          {can("media.produce") && ready && (
            <Button kind="primary" onClick={() => setAdding(true)}>
              {t("media.add")}
            </Button>
          )}
          <Link className="btn" to={`/versions/${version.id}`}>
            {t("tr.guide")}
          </Link>
        </div>
      }
    >
      {!ready && <Notice>{t("media.notReady")}</Notice>}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("media.none")}</Notice>}
      <ul className="grid gap-3">
        {list.data?.map((m) => (
          <Item key={m.id} media={m} version={version} />
        ))}
      </ul>
      {adding && <AddMedia version={version} onClose={() => setAdding(false)} />}
    </Page>
  );
}

function Loaded({ guideId, versionId }: { guideId: string; versionId: string }) {
  const { t } = useI18n();
  const version = useVersion(versionId);
  if (version.data) return <View version={version.data} guideId={guideId} />;
  return <Page title={t("media.open")}>{version.error ? <ErrorNotice error={version.error} onRetry={() => void version.refetch()} /> : <Loading />}</Page>;
}

export function Component() {
  const { guideId = "" } = useParams();
  const [search] = useSearchParams();
  const { t } = useI18n();
  const guide = useGuide(guideId);
  const asked = search.get("version");
  const found =
    guide.data?.versions.find((v) => v.state === "published") ?? guide.data?.versions.find((v) => v.id === asked) ?? guide.data?.versions[0];
  if (found) return <Loaded key={found.id} guideId={guideId} versionId={found.id} />;
  return <Page title={t("media.open")}>{guide.error ? <ErrorNotice error={guide.error} onRetry={() => void guide.refetch()} /> : <Loading />}</Page>;
}

