import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link } from "react-router";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useCourseware, useVideos } from "@/features/courses/data";
import { RowTools, useView, Views } from "@/features/courses/parts";
import { useChange, useKeys } from "@/features/knowledge/data";
import { useRights } from "@/features/knowledge/Rights";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";

type Asset = Schemas["AssetOut"];
type Use = Schemas["RightsUse"];
const KINDS = ["brand_kit", "template", "character", "image", "icon", "audio", "music", "video", "font", "document"] as const;
const PICTURES = [".png", ".jpg", ".jpeg", ".webp"];
/** Which files each kind takes, and under which rule the service checks them. */
const FILES: Record<(typeof KINDS)[number], [kind: Schemas["UploadNew"]["kind"], accept: string] | null> = {
  brand_kit: null, font: null, template: ["template", ".pptx"], character: ["image", PICTURES.join()], image: ["image", PICTURES.join()], icon: ["image", PICTURES.join()],
  audio: ["audio", ".mp3,.wav,.m4a,.ogg"], music: ["audio", ".mp3,.wav,.m4a,.ogg"], video: ["video", ".mp4,.mov,.webm"], document: ["review", ".pdf"],
};

function useAssets() {
  const key = useKeys();
  return useQuery({ queryKey: key("assets"), staleTime: 4 * 60_000, queryFn: ({ signal }) => unwrap(client.GET("/api/assets", { signal })) });
}

export function useRightsUses() {
  const key = useKeys();
  return useQuery({ queryKey: key("rights-uses"), queryFn: ({ signal }) => unwrap(client.GET("/api/rights-uses", { signal })) });
}

export function RightsState({ state, until }: { state: Asset["rights_state"]; until: string | null }) {
  const { t } = useI18n();
  const when = until ? dateTime(until, "en") : "";
  return <Tag kind={state === "valid" ? "good" : "bad"}>{until ? t(`rightsState.${state}`, { when }) : t("rightsState.always")}</Tag>;
}

type Colour = Asset["colours"][number] & { row: string };

function AssetDialog({ asset, kits, onClose }: { asset?: Asset; kits: Asset[]; onClose: () => void }) {
  const { t } = useI18n();
  const rights = useRights();
  const [kind, setKind] = useState<(typeof KINDS)[number]>(asset?.kind ?? "image");
  const [colours, setColours] = useState<Colour[]>(() => (asset?.colours ?? []).map((c) => ({ ...c, row: crypto.randomUUID() })));
  const save = useChange<unknown>(onClose);
  const rule = FILES[kind];
  const picture = rule?.[0] === "image";
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    const archived = ticked(e.currentTarget, "archived").length > 0;
    if (save.isPending) return;
    const body = {
      title: v["title"] ?? "", kind, rights_id: v["rights"] ?? "", kit_id: v["kit"] || null, alt_text: v["alt"] ?? "", note: v["note"] ?? "",
      colours: kind === "brand_kit" ? colours.map(({ name, value, use = "" }) => ({ name, value, use })) : [],
    };
    save.mutate(async () => {
      if (asset) return unwrap(client.PUT("/api/assets/{asset_id}", { params: { path: { asset_id: asset.id } }, body: { ...body, archived, row_version: asset.row_version } }));
      const upload_id = rule && file instanceof File && file.size ? await upload(rule[0], file) : null;
      return unwrap(client.POST("/api/assets", { body: { ...body, upload_id } }));
    });
  };
  const set = (at: number, change: Partial<Colour>) => setColours(colours.map((c, i) => (i === at ? { ...c, ...change } : c)));
  return (
    <Dialog title={asset ? asset.title : t("assets.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error ?? rights.error} />
        <SelectField label={t("assets.kind")} value={kind} onChange={(e) => setKind(KINDS.find((k) => k === e.target.value) ?? "image")}>
          {KINDS.filter((k) => !asset || (k === "brand_kit") === (asset.kind === "brand_kit")).map((k) => (
            <option key={k} value={k}>
              {t(`asset.${k}`)}
            </option>
          ))}
        </SelectField>
        <TextField name="title" label={t("people.name")} defaultValue={asset?.title} required maxLength={200} />
        {!asset && rule && <TextField key={kind} name="file" type="file" accept={rule[1]} label={t("studio.file")} required={picture} />}
        {picture && <TextArea name="alt" label={t("assets.alt")} hint={t("assets.altHint")} defaultValue={asset?.alt_text} maxLength={500} />}
        <SelectField name="rights" label={t("assets.rights")} hint={t("assets.rightsHint")} defaultValue={asset?.rights_id ?? ""} key={rights.data ? "ready" : "loading"} required>
          <option value="">{t("intake.choose")}</option>
          {rights.data?.map((r) => (
            <option key={r.id} value={r.id}>
              {r.title}, {r.holder}
            </option>
          ))}
        </SelectField>
        {kind !== "brand_kit" && (
          <SelectField name="kit" label={t("assets.kit")} defaultValue={asset?.kit_id ?? ""}>
            <option value="">{t("studio.none")}</option>
            {kits.map((k) => (
              <option key={k.id} value={k.id}>
                {k.title}
              </option>
            ))}
          </SelectField>
        )}
        {kind === "brand_kit" && (
          <fieldset className="grid gap-3">
            <legend className="font-semibold">{t("assets.colours")}</legend>
            {colours.map((c, i) => (
              <div key={c.row} className="grid items-end gap-3 sm:grid-cols-[1fr_6rem_1fr_auto]">
                <TextField label={t("assets.colourName", { n: i + 1 })} value={c.name} required maxLength={60} onChange={(e) => set(i, { name: e.target.value })} />
                <TextField type="color" label={t("assets.colour", { n: i + 1 })} value={c.value} onChange={(e) => set(i, { value: e.target.value })} />
                <TextField label={t("assets.colourUse", { n: i + 1 })} value={c.use ?? ""} maxLength={200} onChange={(e) => set(i, { use: e.target.value })} />
                <RowTools name={c.name || String(i + 1)} first last onRemove={() => setColours(colours.filter((_, n) => n !== i))} />
              </div>
            ))}
            <div>
              <Button disabled={colours.length >= 30} onClick={() => setColours([...colours, { row: crypto.randomUUID(), name: "", value: "#1f4e79", use: "" }])}>
                {t("assets.addColour")}
              </Button>
            </div>
          </fieldset>
        )}
        <TextArea name="note" label={t("glossary.note")} defaultValue={asset?.note} maxLength={2000} />
        {asset && <Check name="archived" label={t("assets.archived")} hint={t("assets.archivedHint")} defaultChecked={asset.archived_at !== null} />}
        {save.isPending && !asset && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(asset ? "app.save" : "assets.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function DeclareDialog({ asset, onClose }: { asset: Asset; onClose: () => void }) {
  const { t } = useI18n();
  const videos = useVideos();
  const packages = useCourseware();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const [what, id = ""] = (formValues(e.currentTarget)["where"] ?? "").split(":");
    const body = what === "video" ? { video_id: id } : { courseware_id: id };
    if (!save.isPending) save.mutate(() => unwrap(client.POST("/api/assets/{asset_id}/uses", { params: { path: { asset_id: asset.id } }, body })));
  };
  return (
    <Dialog title={t("assets.declareNamed", { name: asset.title })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>{t("assets.declareHelp")}</p>
        <ErrorNotice error={save.error ?? videos.error ?? packages.error} />
        <SelectField name="where" label={t("assets.where")} required>
          <option value="">{t("intake.choose")}</option>
          <optgroup label={t("build.video")}>
            {videos.data?.map((v) => (
              <option key={v.id} value={`video:${v.id}`}>
                {v.title}
              </option>
            ))}
          </optgroup>
          <optgroup label={t("build.live")}>
            {packages.data?.map((v) => (
              <option key={v.id} value={`package:${v.id}`}>
                {v.title}
              </option>
            ))}
          </optgroup>
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("assets.declare")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Everything that one rights record covers. Also shown before somebody changes the record. */
export function Uses({ uses }: { uses: Use["uses"] }) {
  const { t } = useI18n();
  const { can } = useMe();
  const drop = useChange<unknown>();
  if (!uses.length) return <p className="text-muted">{t("assets.unused")}</p>;
  const path = (u: Use["uses"][number]) =>
    u.kind === "course" ? (can("course.manage") ? `/courses/${u.id}` : null) : u.kind === "guide" ? (can("knowledge.read") ? `/guides/${u.id}/media` : null) : "/localisation?view=voice";
  return (
    <>
      <ErrorNotice error={drop.error} />
      <ul className="grid gap-1">
        {uses.map((u, i) => {
          const to = path(u);
          return (
            <li key={i} className="flex flex-wrap items-center gap-2">
              <span className="text-muted">{t(`use.${u.kind}`)}</span>
              {to ? <Link to={to}>{u.title}</Link> : u.title}
              {u.live && <Tag kind="strong">{t("assets.live")}</Tag>}
              {can("asset.manage") &&
                u.declared.map((id) => (
                  <Button key={id} aria-label={t("assets.undeclareNamed", { name: u.title })} onClick={() => drop.mutate(() => unwrap(client.DELETE("/api/asset-uses/{use_id}", { params: { path: { use_id: id } } })))}>
                    {t("assets.undeclare")}
                  </Button>
                ))}
            </li>
          );
        })}
      </ul>
    </>
  );
}

function Library() {
  const { t } = useI18n();
  const { can } = useMe();
  const list = useAssets();
  const [kind, setKind] = useState("");
  const [query, setQuery] = useState("");
  const [old, setOld] = useState(false);
  const [open, setOpen] = useState<{ what: "add" } | { what: "edit" | "declare"; asset: Asset } | null>(null);
  const manage = can("asset.manage");
  const kits = list.data?.filter((a) => a.kind === "brand_kit" && !a.archived_at) ?? [];
  const wanted = query.trim().toLowerCase();
  const shown = list.data?.filter((a) => (old || !a.archived_at) && (!kind || a.kind === kind) && a.title.toLowerCase().includes(wanted)) ?? [];
  return (
    <Panel title={t("assets.library")}>
      {manage && (
        <div>
          <Button kind="primary" onClick={() => setOpen({ what: "add" })}>
            {t("assets.add")}
          </Button>
        </div>
      )}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <Notice>{t("assets.none")}</Notice>}
      {list.data && list.data.length > 0 && (
        <div className="grid items-end gap-4 sm:grid-cols-3">
          <SelectField label={t("assets.kind")} value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">{t("loc.all")}</option>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {t(`asset.${k}`)}
              </option>
            ))}
          </SelectField>
          <TextField type="search" label={t("courses.find")} value={query} onChange={(e) => setQuery(e.target.value)} />
          <Check label={t("assets.withArchived")} checked={old} onChange={(e) => setOld(e.target.checked)} />
        </div>
      )}
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((a) => (
          <li key={a.id} className="grid content-start gap-2 border-t border-line pt-3">
            {a.url && a.media_type?.startsWith("image/") && <img src={a.url} alt={a.alt_text} loading="lazy" className="h-36 w-full rounded-md border border-line bg-paper object-contain" />}
            {/* Library sounds have no words of their own to show. */}
            {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
            {a.url && a.media_type?.startsWith("audio/") && <audio controls preload="none" src={a.url} aria-label={a.title} className="w-full" />}
            <h3 className="font-semibold">{a.title}</h3>
            <p className="flex flex-wrap gap-2">
              <Tag>{t(`asset.${a.kind}`)}</Tag>
              <RightsState state={a.rights_state} until={a.expires_at} />
              {a.archived_at && <Tag>{t("assets.archived")}</Tag>}
            </p>
            <p className="text-sm text-muted">{a.rights}</p>
            {a.url && !a.media_type?.startsWith("image/") && !a.media_type?.startsWith("audio/") && <a href={a.url}>{a.filename}</a>}
            {a.colours.length > 0 && (
              <ul className="grid gap-1">
                {a.colours.map((c) => (
                  <li key={c.name} className="flex items-start gap-2">
                    <span aria-hidden className="size-6 shrink-0 rounded-sm border border-control" style={{ background: c.value }} />
                    <span className="min-w-0">
                      {c.name} <bdi className="text-muted">{c.value}</bdi>
                      {c.use && <span className="block text-sm text-muted">{c.use}</span>}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {a.note && <p className="text-sm">{a.note}</p>}
            {manage && (
              <div className="flex flex-wrap gap-2">
                <Button aria-label={t("tasks.changeNamed", { name: a.title })} onClick={() => setOpen({ what: "edit", asset: a })}>
                  {t("tasks.change")}
                </Button>
                {a.kind !== "brand_kit" && (
                  <Button aria-label={t("assets.declareNamed", { name: a.title })} onClick={() => setOpen({ what: "declare", asset: a })}>
                    {t("assets.declare")}
                  </Button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {open?.what === "add" && <AssetDialog kits={kits} onClose={() => setOpen(null)} />}
      {open?.what === "edit" && <AssetDialog asset={open.asset} kits={kits} onClose={() => setOpen(null)} />}
      {open?.what === "declare" && <DeclareDialog asset={open.asset} onClose={() => setOpen(null)} />}
    </Panel>
  );
}

function Where() {
  const { t } = useI18n();
  const list = useRightsUses();
  const rank = { expired: 0, expiring: 1, valid: 2 };
  if (list.error) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  if (!list.data.length) return <Notice>{t("rights.none")}</Notice>;
  return (
    <Panel title={t("assets.uses")}>
      <p className="max-w-prose">{t("assets.usesHelp")}</p>
      <ul className="divide-y divide-line">
        {[...list.data]
          .sort((a, b) => rank[a.state] - rank[b.state])
          .map((r) => (
            <li key={r.rights_id} className="grid gap-2 py-4">
              <h3 className="flex flex-wrap items-center gap-2 font-semibold">
                {r.title} <RightsState state={r.state} until={r.expires_at} />
              </h3>
              <p className="text-sm text-muted">
                {named(t, "rightsKind", r.kind)}, {r.holder}
              </p>
              <Uses uses={r.uses} />
            </li>
          ))}
      </ul>
    </Panel>
  );
}

const VIEWS = ["library", "uses"] as const;

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const view = useView(VIEWS);
  return (
    <Page title={t("nav.assets")}>
      {can("rights.manage") && (
        <p>
          <Link to="/rights">{t("assets.records")}</Link>
        </p>
      )}
      <Views label={t("projects.parts")} now={view} views={[["library", "assets.library"], ["uses", "assets.uses"]]} />
      {view === "library" ? <Library /> : <Where />}
    </Page>
  );
}
