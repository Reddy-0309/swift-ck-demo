import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button, Dialog, ErrorNotice, Notice, Panel, Tag } from "@/design/ui";
import { GuideText } from "@/features/knowledge/parts";
import { PackageView } from "@/features/learn/PackageFrame";
import { VideoView, type Place } from "@/features/learn/VideoPlayer";
import { client, unwrap } from "@/lib/api";
import { named } from "@/lib/content";
import { direction, useI18n } from "@/lib/i18n";
import { AppLink } from "./AppLink";
import { Comment, CommentForm, type Anchor } from "./Comments";
import type { ClientBuild, Pin, StaffBuild } from "./data";
import { Surface, type Spot } from "./Surface";

type Build = ClientBuild | StaffBuild;
type Scene = Build["scenes"][number];

/** A package or a film of a build, opened on request. Nothing it reports is kept. */
function Opened({ build, scene, place, wrap }: { build: Build; scene?: string; place?: React.Ref<Place>; wrap?: (view: ReactNode) => ReactNode }) {
  const { t } = useI18n();
  const film = build.kind === "video" || build.scenes.find((s) => s.key === scene)?.opens === "video";
  const params = { path: { build_id: build.id }, query: scene ? { scene } : {} };
  const open = useMutation({
    mutationFn: async () =>
      film
        ? { play: await unwrap(client.POST("/api/builds/{build_id}/play", { params })), launch: null }
        : { launch: await unwrap(client.POST("/api/builds/{build_id}/launch", { params })), play: null },
  });
  if (open.data?.play) return <VideoView key={open.data.play.id} session={open.data.play} language={build.language} onAgain={() => open.mutate()} {...(place ? { place } : {})} />;
  if (open.data?.launch) {
    const view = <PackageView launch={open.data.launch} />;
    return wrap ? wrap(view) : view;
  }
  return (
    <div className="grid gap-3">
      <ErrorNotice error={open.error} />
      <div>
        <Button kind="primary" busy={open.isPending} onClick={() => open.mutate()}>
          {t(film ? "review.openFilm" : "review.openLive")}
        </Button>
      </div>
    </div>
  );
}

function SceneText({ scene, language }: { scene: Scene; language: string }) {
  const { t } = useI18n();
  // A storyboard says what is on the screen, shown and spoken. Everything else is text of a guide.
  if (!scene.lines.some((l) => ["screen", "visual", "narration"].includes(l.kind))) {
    return <GuideText lines={scene.lines.map((l, i) => ({ id: String(i), type: l.kind, text: l.text }))} language={language} />;
  }
  return (
    <dl className="grid gap-3">
      {scene.lines.map((l, i) => (
        <div key={i}>
          <dt className="text-sm font-semibold text-muted">{named(t, "scene", l.kind)}</dt>
          <dd lang={language} dir={direction(language)} className="whitespace-pre-line">
            {l.text}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** The build beside its comments, for the team and for the client. */
export function BuildView({ build, staff, may }: { build: Build; staff: boolean; may: boolean }) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState<string | null>(null);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const [all, setAll] = useState(false);
  const [scene, setScene] = useState<Scene | null>(null);
  const film = useRef<Place>(null);
  const pins: Pin[] = build.pins;
  const numbers = new Map(pins.map((p, i) => [p.id, i + 1]));
  const shown = pins.filter((p) => all || p.state !== "verified");
  const hidden = pins.length - shown.length;

  useEffect(() => {
    if (!chosen) return;
    document.getElementById(`comment-${chosen}`)?.focus();
  }, [chosen]);

  const spotOf = (a: Anchor | null): Spot | null => (a?.x != null && a.y != null ? { x: a.x, y: a.y } : null);
  const start = (a: Anchor) => {
    setChosen(null);
    setAnchor(a);
  };
  const comment = (a: Anchor, name: string) =>
    may && (
      <Button aria-label={name} onClick={() => start(a)}>
        {t("review.add")}
      </Button>
    );
  const show = (p: Pin) => {
    const a = p.anchor;
    if (a.seconds != null) {
      return () => {
        setChosen(p.id);
        film.current?.go(a.seconds ?? 0);
      };
    }
    const id = a.page != null ? `page-${a.page}` : build.scenes.some((s) => s.key === a.scene) ? `scene-${a.scene ?? ""}` : null;
    if (!id) return null;
    return () => {
      setChosen(p.id);
      document.getElementById(id)?.scrollIntoView({ block: "center" });
    };
  };
  const surface = (view: ReactNode, on: Pin[], place: Anchor, here: boolean, cover: boolean) => (
    <Surface
      pins={on}
      numbers={numbers}
      chosen={chosen}
      onChoose={setChosen}
      cover={cover}
      spot={here ? spotOf(anchor) : null}
      onSpot={may ? (spot) => start({ ...place, ...spot }) : null}
    >
      {view}
    </Surface>
  );

  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="grid min-w-0 gap-5">
        {build.address && build.version && <AppLink address={build.address} version={build.version} />}
        {build.kind === "pdf" &&
          build.pages.map((p) => (
            <figure key={p.number} id={`page-${p.number}`} className="grid gap-2">
              <figcaption className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                {t("review.page", { n: p.number })}
                {comment({ page: p.number, x: 0.5, y: 0.5 }, t("review.addPage", { n: p.number }))}
              </figcaption>
              {surface(
                <img src={p.url} width={p.width} height={p.height} alt={t("review.page", { n: p.number })} className="block h-auto w-full" />,
                shown.filter((x) => x.anchor.page === p.number),
                { page: p.number },
                anchor?.page === p.number,
                false,
              )}
            </figure>
          ))}
        {build.kind === "video" && (
          <>
            <Opened build={build} place={film} />
            {may && (
              <div>
                <Button onClick={() => start({ seconds: Math.round((film.current?.now() ?? 0) * 10) / 10 })}>{t("review.addTime")}</Button>
              </div>
            )}
          </>
        )}
        {build.kind === "live" && (
          <>
            <Opened
              build={build}
              wrap={(view) => surface(view, shown.filter((x) => x.id === chosen), {}, anchor !== null, true)}
            />
            {comment({ x: 0.5, y: 0.5 }, t("review.addScreen"))}
          </>
        )}
        {build.scenes.length > 0 && (
          <ol className="grid gap-4">
            {build.scenes.map((s, i) => {
              const title = s.title || t("review.passage", { n: i + 1 });
              const own = shown.filter((p) => p.anchor.scene === s.key);
              return (
                <li key={s.key} id={`scene-${s.key}`} className="grid gap-3 rounded-lg border border-line bg-surface p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-base">
                      <bdi>{i + 1}.</bdi> <span lang={s.title ? build.language : undefined}>{title}</span>
                    </h2>
                    {comment({ scene: s.key }, t("review.addScene", { name: title }))}
                  </div>
                  <SceneText scene={s} language={build.language} />
                  {s.opens && (
                    <div>
                      <Button onClick={() => setScene(s)}>{t(s.opens === "video" ? "review.openFilm" : "review.openLive")}</Button>
                    </div>
                  )}
                  {own.length > 0 && (
                    <p className="flex flex-wrap items-center gap-2 text-sm">
                      {t("review.commentsHere")}
                      {own.map((p) => (
                        <Button key={p.id} aria-pressed={chosen === p.id} aria-label={t("review.pin", { n: numbers.get(p.id) ?? 0, text: p.body.slice(0, 80) })} onClick={() => setChosen(p.id)}>
                          {numbers.get(p.id)}
                        </Button>
                      ))}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </div>
      <aside aria-label={t("review.comments")} className="grid gap-3 lg:sticky lg:top-3 lg:max-h-[calc(100dvh-1.5rem)] lg:overflow-y-auto lg:pe-1">
        {anchor && (
          <CommentForm
            build={build}
            anchor={anchor}
            screen={build.kind === "live" && anchor.x != null}
            staff={staff}
            onDone={() => setAnchor(null)}
          />
        )}
        <Panel title={t("review.comments")}>
          <div className="flex flex-wrap gap-2">
            {may && <Button onClick={() => start({})}>{t("review.addGeneral")}</Button>}
            {(hidden > 0 || all) && (
              <Button aria-pressed={all} onClick={() => setAll(!all)}>
                {all ? t("review.hideVerified") : t("review.showVerified", { n: hidden })}
              </Button>
            )}
          </div>
          {shown.length === 0 && <Notice>{t("review.noComments")}</Notice>}
          <ol className="grid gap-2">
            {shown.map((p) => (
              <Comment key={p.id} build={build} pin={p} number={numbers.get(p.id) ?? 0} staff={staff} chosen={chosen === p.id} onShow={show(p)} />
            ))}
          </ol>
        </Panel>
      </aside>
      {scene && (
        <Dialog wide title={scene.title} onClose={() => setScene(null)}>
          <Opened build={build} scene={scene.key} />
        </Dialog>
      )}
    </div>
  );
}

export function SignOffs({ build }: { build: Build }) {
  const { t } = useI18n();
  return (
    <>
      {build.sign_offs.map((s, i) => (
        <Notice key={i} kind={s.decision === "approved" ? "done" : "error"}>
          <p>
            <Tag kind={s.decision === "approved" ? "good" : "bad"}>{named(t, "decision", `${s.kind}_${s.decision}`)}</Tag> {s.by ?? t("audit.system")}
          </p>
          {s.note && <p className="whitespace-pre-line">{s.note}</p>}
        </Notice>
      ))}
    </>
  );
}
