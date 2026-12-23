import { useMutation } from "@tanstack/react-query";
import { Maximize, Play } from "lucide-react";
import { useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref, type SyntheticEvent } from "react";
import { Button, ErrorNotice, Notice, Panel, SelectField, TextField } from "@/design/ui";
import { Isolated, LanguageName } from "@/features/knowledge/parts";
import { ApiError, client, unwrap, type Schemas } from "@/lib/api";
import { clock } from "@/lib/format";
import { direction, useI18n } from "@/lib/i18n";
import { attach, canPlay, type Player } from "./hls";
import { useProgress, useProgressOnLeave, type StepPath } from "./parts";
import { isAnswered, QuestionField, type Given } from "./Quiz";
import { Watched } from "./watched";

type Session = Schemas["PlayOut"];
type AskedAt = Schemas["AskedAt"];
const BEAT_MS = 15_000;
/** The name of the viewer changes place, so that cropping one corner does not remove it. */
const MARK_SECONDS = 15;
const MARK_AT = ["end-3 top-3", "start-3 top-1/2", "start-3 top-3", "end-3 top-1/2"];

function Transcript({ tracks, now, onSeek }: { tracks: Schemas["CaptionTrack"][]; now: number; onSeek: (to: number) => void }) {
  const { t, language: mine } = useI18n();
  const [language, setLanguage] = useState(() => (tracks.find((x) => x.language === mine) ?? tracks[0])?.language ?? "");
  const [query, setQuery] = useState("");
  const track = tracks.find((x) => x.language === language);
  if (!track) return null;
  const wanted = query.trim().toLocaleLowerCase(language);
  const cues = track.cues.filter((c) => c.text.toLocaleLowerCase(language).includes(wanted));
  return (
    <Panel title={t("video.transcript")}>
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField type="search" label={t("video.search")} value={query} lang={language} dir={direction(language)} onChange={(e) => setQuery(e.target.value)} />
        {tracks.length > 1 && (
          <SelectField label={t("account.language")} value={language} onChange={(e) => setLanguage(e.target.value)}>
            {tracks.map((x) => (
              <option key={x.language} value={x.language} lang={x.language}>
                {new Intl.DisplayNames([x.language], { type: "language" }).of(x.language)}
              </option>
            ))}
          </SelectField>
        )}
      </div>
      <p role="status" className={wanted && cues.length === 0 ? "" : "sr-only"}>
        {wanted ? (cues.length === 0 ? t("video.noMatch") : String(cues.length)) : ""}
      </p>
      <ol className="max-h-80 overflow-y-auto" lang={language} dir={direction(language)}>
        {cues.map((c) => {
          const current = now >= c.start && now < c.end;
          return (
            <li key={c.start}>
              <button
                type="button"
                aria-current={current || undefined}
                onClick={() => onSeek(c.start)}
                className={`flex min-h-11 w-full gap-3 rounded-sm border-s-4 px-2 py-2 text-start hover:bg-paper ${current ? "border-brand font-semibold" : "border-transparent"}`}
              >
                <bdi className="min-w-12 text-muted tabular-nums">{clock(c.start)}</bdi>
                <span>
                  <Isolated text={c.text} language={language} />
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}

function VideoQuestion({ session, asked, language, onDone }: { session: Session; asked: AskedAt; language: string; onDone: () => void }) {
  const { t } = useI18n();
  const [given, setGiven] = useState<Given>();
  const box = useRef<HTMLFormElement>(null);
  useEffect(() => box.current?.focus(), []);
  const send = useMutation({
    mutationFn: (body: Given) => unwrap(client.POST("/api/play/{play_id}/answer", { params: { path: { play_id: session.id } }, body })),
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (given && isAnswered(given) && !send.isPending) send.mutate(given);
  };
  return (
    <form ref={box} tabIndex={-1} aria-label={t("video.question")} onSubmit={submit} className="grid gap-4 bg-surface p-4 outline-none">
      <QuestionField asked={asked} language={language} given={given} onChange={setGiven} />
      <ErrorNotice error={send.error} />
      {send.data && (
        <Notice kind={send.data.right ? "done" : "error"}>
          <p className="font-semibold">{t(send.data.right ? "quiz.right" : "quiz.wrong")}</p>
          <p lang={language} dir={direction(language)}>
            {send.data.explanation}
          </p>
        </Notice>
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" kind={send.data ? "plain" : "primary"} busy={send.isPending}>
          {t("video.check")}
        </Button>
        {send.data && (
          <Button kind="primary" onClick={onDone}>
            {t("video.goOn")}
          </Button>
        )}
      </div>
    </form>
  );
}

export interface Place {
  now: () => number;
  go: (seconds: number) => void;
}

/** ``place`` lets the page around it read and set the time, for comments on a moment. */
export function VideoView({ session, language, onAgain, onDone, place }: { session: Session; language: string; onAgain: () => void; onDone?: () => void; place?: Ref<Place> }) {
  const { t } = useI18n();
  const box = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const player = useRef<Player>(null);
  const [heights, setHeights] = useState<number[]>([]);
  const [now, setNow] = useState(session.position);
  const [percent, setPercent] = useState<number | null>(null);
  const [stopped, setStopped] = useState(0);
  const [answered, setAnswered] = useState<string[]>(session.answered);
  const [open, setOpen] = useState<AskedAt | null>(null);
  const [supported] = useState(canPlay);
  const watched = useMemo(() => new Watched(), []);
  const report = useRef<() => void>(() => undefined);
  const finished = useRef(onDone);
  useEffect(() => {
    finished.current = onDone;
  }, [onDone]);

  useEffect(() => {
    const el = video.current;
    if (!el || !supported) return;
    const from = session.position < session.seconds - 3 ? session.position : 0;
    const p = attach(el, session.playlist, from, {
      ready: () => setHeights([...new Set(p.heights())].sort((a, b) => b - a)),
      refused: (status) => setStopped(status || 503),
    });
    player.current = p;
    if (el.textTracks.length === 0) {
      for (const c of session.captions) {
        const track = el.addTextTrack("captions", new Intl.DisplayNames([c.language], { type: "language" }).of(c.language), c.language);
        track.mode = "disabled";
        for (const cue of c.cues) track.addCue(new VTTCue(cue.start, cue.end, cue.text));
      }
    }

    let was = false;
    const beat = () => {
      const ranges = watched.take();
      const body = { watched: ranges, position: el.currentTime, playing: !el.paused };
      if (ranges.length === 0 && el.paused) return;
      unwrap(client.POST("/api/play/{play_id}/beat", { params: { path: { play_id: session.id } }, body })).then(
        (r) => {
          setPercent(r.watched_percent);
          if (r.done && !was) finished.current?.();
          was = r.done;
        },
        (e: unknown) => {
          if (e instanceof ApiError && (e.status === 409 || e.status === 404)) {
            el.pause();
            setStopped(409);
          }
        },
      );
    };
    report.current = beat;
    const timer = setInterval(beat, BEAT_MS);
    addEventListener("pagehide", beat);
    return () => {
      beat();
      clearInterval(timer);
      removeEventListener("pagehide", beat);
      p.stop();
    };
  }, [session, supported, watched]);

  const time = () => {
    const el = video.current;
    if (!el) return;
    setNow(el.currentTime);
    if (!el.paused && !el.seeking) watched.tick(el.currentTime, el.playbackRate);
    const due = session.questions.find((q) => q.at <= el.currentTime && !answered.includes(q.id));
    if (due && !open) {
      el.pause();
      setOpen(due);
    }
  };
  const seek = (to: number) => {
    if (video.current) video.current.currentTime = to;
  };

  useImperativeHandle(place, () => ({
    now: () => video.current?.currentTime ?? 0,
    go: (seconds) => {
      video.current?.pause();
      seek(seconds);
      video.current?.focus();
    },
  }));

  if (!supported) return <Notice kind="error">{t("video.unsupported")}</Notice>;
  if (stopped) {
    return (
      <Notice kind="error">
        <p>{t(stopped === 409 ? "video.elsewhere" : "error.unavailable")}</p>
        <Button className="mt-2" onClick={onAgain}>
          {t(stopped === 409 ? "video.here" : "app.retry")}
        </Button>
      </Notice>
    );
  }
  const tall = session.height > session.width;
  return (
    <div className="grid gap-4">
      <Panel>
        <div ref={box} className="relative grid content-center overflow-hidden rounded-md bg-black">
          {/* The effect above adds the captions as text tracks, from the words this page already has. */}
          {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
          <video
            ref={video}
            controls={open === null}
            controlsList="nofullscreen nodownload"
            disablePictureInPicture
            playsInline
            poster={session.thumbnail ?? undefined}
            aria-label={session.title}
            onTimeUpdate={time}
            onPlay={() => open && video.current?.pause()}
            onSeeking={() => watched.stop()}
            onPause={() => {
              watched.stop();
              report.current();
            }}
            className={`mx-auto w-full ${tall ? "max-h-[75dvh]" : ""}`}
            style={{ aspectRatio: `${session.width} / ${session.height}` }}
          />
          {session.watermark && (
            <p aria-hidden className={`pointer-events-none absolute rounded-sm bg-black/50 px-2 text-sm text-white ${MARK_AT[Math.floor(now / MARK_SECONDS) % MARK_AT.length] ?? ""}`}>
              {session.watermark}
            </p>
          )}
          {open && (
            <VideoQuestion
              key={open.id}
              session={session}
              asked={open}
              language={language}
              onDone={() => {
                setAnswered([...answered, open.id]);
                setOpen(null);
                report.current();
                void video.current?.play();
              }}
            />
          )}
        </div>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-40">
            <SelectField label={t("video.quality")} defaultValue="0" onChange={(e) => player.current?.choose(Number(e.target.value))}>
              <option value="0">{t("video.auto")}</option>
              {heights.map((h) => (
                <option key={h} value={h}>
                  {h}p
                </option>
              ))}
            </SelectField>
          </div>
          {percent !== null && <p className="text-sm text-muted">{t("video.watched", { percent })}</p>}
          {document.fullscreenEnabled && (
            <Button onClick={() => void (document.fullscreenElement ? document.exitFullscreen() : box.current?.requestFullscreen())}>
              <Maximize aria-hidden className="size-5" />
              {t("package.full")}
            </Button>
          )}
        </div>
        {session.captions.length > 0 && (
          <p className="text-sm text-muted">
            {t("video.captions")}:{" "}
            {session.captions.map((c, i) => (
              <span key={c.language}>
                {i > 0 && ", "}
                <LanguageName code={c.language} />
              </span>
            ))}
          </p>
        )}
      </Panel>
      {session.captions.length > 0 && <Transcript tracks={session.captions} now={now} onSeek={seek} />}
    </div>
  );
}

export function VideoStep({ path, language }: { path: StepPath; language: string }) {
  const { t } = useI18n();
  const progress = useProgress();
  useProgressOnLeave();
  const open = useMutation({
    mutationFn: () => unwrap(client.POST("/api/learn/courses/{course_id}/steps/{step_id}/play", { params: { path } })),
  });
  const start = () => open.mutate();
  if (open.isSuccess) {
    return <VideoView key={open.data.id} session={open.data} language={language} onAgain={start} onDone={() => void progress()} />;
  }
  return (
    <Panel>
      <ErrorNotice error={open.error} />
      <div>
        <Button kind="primary" busy={open.isPending} onClick={start}>
          <Play aria-hidden className="size-5 rtl:-scale-x-100" />
          {t("video.open")}
        </Button>
      </div>
    </Panel>
  );
}
