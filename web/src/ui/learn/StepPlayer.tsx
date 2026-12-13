import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, apiUrl } from "../../lib/api";
import {
  STANDARD_LABEL,
  stepLabel,
  type MyCourse,
  type MyItem,
  type QuizOutcome,
  type QuizResult,
} from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../icons";
import { Button, ErrorNotice, Notice, Pill } from "../kit";
import { GuideChips, ProgressBar } from "./CourseOutline";
import { LessonView, VideoBlock } from "./Lesson";

interface PlayerProps {
  courseId: string;
  itemId: string;
  base: string;
  guideHref?: (task: string) => string;
  certificateHref?: (id: string) => string;
}

/** One step of a course: a lesson, a quiz, a link or video, or a hosted SCORM / xAPI / cmi5 package. */
export function StepPlayer({ courseId, itemId, base, guideHref, certificateHref }: PlayerProps) {
  const item = useQuery(() => api.get<MyItem>(`/learn/items/${itemId}`), [itemId]);
  const course = useQuery(() => api.get<MyCourse>(`/learn/courses/${courseId}`), [courseId]);
  const navigate = useNavigate();
  const it = item.data;
  const c = course.data;

  const { reload: reloadItem } = item;
  const { reload: reloadCourse } = course;
  const refresh = useCallback(async () => {
    await Promise.all([reloadItem(), reloadCourse()]);
  }, [reloadItem, reloadCourse]);

  const index = c ? c.items.findIndex((s) => s.id === itemId) : -1;
  const following = c && index >= 0 ? c.items.slice(index + 1).find((s) => !s.locked || s.state !== "done") : undefined;
  const done = it?.state === "done";

  return (
    <div className="lx lx-player">
      <Link to={base} className="lx-back">
        <Icon name="chevronLeft" size={16} />
        {c?.title ?? "Course"}
      </Link>
      <ErrorNotice error={item.error ?? course.error} />
      {it && c && (
        <>
          <header className="lx-head tight">
            <div className="lx-meta">
              <Pill>{stepLabel(it)}</Pill>
              <span className="muted small">
                Step {index + 1} of {c.items.length}
              </span>
              {done && <Pill tone="green">Done</Pill>}
            </div>
            <h1>{it.title}</h1>
            <ProgressBar value={c.progress} label="Course progress" />
          </header>

          {it.kind === "lesson" && <LessonStep item={it} onDone={refresh} />}
          {it.kind === "link" && <LinkStep item={it} onDone={refresh} />}
          {it.kind === "video" && <VideoStep item={it} onDone={refresh} />}
          {it.kind === "quiz" && <QuizStep item={it} onChange={refresh} />}
          {it.kind === "package" && <PackageStep item={it} onProgress={refresh} />}

          {it.guides.length > 0 && (
            <section className="lx-onjob" aria-label="On the job">
              <h2>On the job</h2>
              <p className="muted small">Approved guidance for the work this step covers.</p>
              <GuideChips guides={it.guides} href={guideHref} />
            </section>
          )}

          <footer className="lx-foot">
            {done && c.status === "completed" && c.certificate_id && certificateHref ? (
              <Link className="btn btn-lg" to={certificateHref(c.certificate_id)}>
                <Icon name="shield" size={16} />
                View your certificate
              </Link>
            ) : done && following ? (
              <Button size="lg" onClick={() => navigate(`${base}/${following.id}`)}>
                Next: {following.title}
                <Icon name="chevronRight" size={16} />
              </Button>
            ) : done ? (
              <Link className="btn btn-lg" to={base}>
                Back to the course
              </Link>
            ) : null}
          </footer>
        </>
      )}
    </div>
  );
}

function LessonStep({ item, onDone }: { item: MyItem; onDone: () => Promise<void> }) {
  const action = useAction();
  return (
    <>
      <LessonView blocks={item.body.blocks ?? []} />
      <ErrorNotice error={action.error} />
      {item.state !== "done" && (
        <Button size="lg" busy={action.busy} onClick={() => void action.run(() => api.post(`/learn/items/${item.id}/complete`), () => void onDone())}>
          <Icon name="check" size={16} />
          Mark as done
        </Button>
      )}
    </>
  );
}

function LinkStep({ item, onDone }: { item: MyItem; onDone: () => Promise<void> }) {
  const action = useAction();
  const url = item.body.url ?? "";
  return (
    <>
      {item.body.note && <p>{item.body.note}</p>}
      <VideoBlock url={url} />
      <p className="muted small">
        <a href={url} target="_blank" rel="noopener noreferrer">
          Open in a new tab
        </a>{" "}
        if it does not show here.
      </p>
      <ErrorNotice error={action.error} />
      {item.state !== "done" && (
        <Button size="lg" busy={action.busy} onClick={() => void action.run(() => api.post(`/learn/items/${item.id}/complete`), () => void onDone())}>
          <Icon name="check" size={16} />
          Mark as done
        </Button>
      )}
    </>
  );
}

/** A video the course hosts. It counts as watched at the end, or once nearly all of it has played. */
function VideoStep({ item, onDone }: { item: MyItem; onDone: () => Promise<void> }) {
  const [src, setSrc] = useState<string | null>(null);
  const launch = useAction<{ url: string }>();
  const action = useAction();
  const sent = useRef(false);
  const finish = useCallback(() => {
    if (sent.current || item.state === "done") return;
    sent.current = true;
    void action.run(
      () => api.post(`/learn/items/${item.id}/complete`),
      () => void onDone(),
    ).then((r) => {
      if (r === null) sent.current = false;
    });
  }, [action, item.id, item.state, onDone]);

  useEffect(() => {
    void launch.run(
      () => api.post<{ url: string }>(`/learn/items/${item.id}/launch`),
      (r) => setSrc(apiUrl(r.url)),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.id]);

  return (
    <>
      <ErrorNotice error={launch.error ?? action.error} />
      {src && (
        <video
          className="lx-video"
          controls
          preload="metadata"
          playsInline
          src={src}
          aria-label={item.title}
          onEnded={finish}
          onTimeUpdate={(e) => {
            const v = e.currentTarget;
            if (v.duration > 0 && v.currentTime / v.duration >= 0.9) finish();
          }}
        >
          Your browser cannot play this video.
        </video>
      )}
      {item.state !== "done" && (
        <p className="muted small">This step is marked done when you have watched nearly all of the video.</p>
      )}
      {item.state !== "done" && (
        <Button variant="secondary" busy={action.busy} onClick={() => void action.run(() => api.post(`/learn/items/${item.id}/complete`), () => void onDone())}>
          <Icon name="check" size={16} />
          I have watched it
        </Button>
      )}
    </>
  );
}

function QuizStep({ item, onChange }: { item: MyItem; onChange: () => Promise<void> }) {
  const questions = item.body.questions ?? [];
  const [answers, setAnswers] = useState<Record<string, string[]>>({});
  const [outcome, setOutcome] = useState<QuizOutcome | null>(null);
  const action = useAction<QuizOutcome>();
  const previous = item.body.last;
  const results: QuizResult[] | undefined = outcome?.results ?? undefined;
  const byId = useMemo(() => new Map((results ?? []).map((r) => [r.id, r])), [results]);
  const tries = outcome?.tries ?? item.body.tries ?? 0;
  const maxTries = item.body.max_tries ?? null;
  const out = maxTries !== null && tries >= maxTries && item.state !== "done";
  const answered = questions.every((q) => (answers[q.id] ?? []).length > 0);

  function pick(qid: string, oid: string, multiple: boolean) {
    setAnswers((a) => {
      const now = a[qid] ?? [];
      return { ...a, [qid]: multiple ? (now.includes(oid) ? now.filter((x) => x !== oid) : [...now, oid]) : [oid] };
    });
  }

  function retry() {
    setOutcome(null);
    setAnswers({});
  }

  return (
    <>
      <p className="muted">
        Pass mark {item.body.pass_mark}%.
        {maxTries ? ` You can try ${maxTries} ${maxTries === 1 ? "time" : "times"}; ${Math.max(0, maxTries - tries)} left.` : ""}
        {previous && !outcome && ` Your last score was ${Math.round(previous.score)}%.`}
      </p>
      {outcome && (
        <Notice tone={outcome.passed ? "ok" : "warn"}>
          <strong>{outcome.passed ? "Passed" : "Not passed"}</strong> — {outcome.right} of {outcome.total} right ({Math.round(outcome.score)}%).
          {!outcome.passed && !out && " Read the explanations, then try again."}
        </Notice>
      )}
      <ol className="lx-quiz">
        {questions.map((q, n) => {
          const r = byId.get(q.id);
          return (
            <li key={q.id} className={r ? (r.correct ? "right" : "wrong") : ""}>
              <fieldset disabled={!!outcome || out}>
                <legend>
                  <span className="num">{n + 1}.</span> {q.prompt}
                  {q.multiple && <span className="muted small"> Choose all that apply.</span>}
                </legend>
                {q.options.map((o) => {
                  const checked = (answers[q.id] ?? []).includes(o.id);
                  const isRight = r?.correct_ids.includes(o.id);
                  return (
                    <label key={o.id} className={`lx-option${checked ? " on" : ""}${r && isRight ? " key" : ""}`}>
                      <input type={q.multiple ? "checkbox" : "radio"} name={q.id} checked={checked} onChange={() => pick(q.id, o.id, q.multiple)} />
                      <span>{o.text}</span>
                    </label>
                  );
                })}
                {r && r.explanation && <p className="lx-explain">{r.explanation}</p>}
              </fieldset>
            </li>
          );
        })}
      </ol>
      <ErrorNotice error={action.error} />
      {out && <Notice tone="warn">You have used every attempt. Ask your manager to reset this quiz.</Notice>}
      {!outcome && !out && item.state !== "done" && (
        <Button
          size="lg"
          disabled={!answered}
          busy={action.busy}
          onClick={() =>
            void action.run(
              () => api.post<QuizOutcome>(`/learn/items/${item.id}/submit`, { answers }),
              (o) => {
                setOutcome(o);
                void onChange();
              },
            )
          }
        >
          Check my answers
        </Button>
      )}
      {outcome && !outcome.passed && !out && (
        <Button size="lg" variant="secondary" icon="reset" onClick={retry}>
          Try again
        </Button>
      )}
      {!outcome && item.state === "done" && previous && <Notice tone="ok">You passed this quiz.</Notice>}
    </>
  );
}

/** A hosted package runs in a sandboxed frame and reports progress through the server. */
function PackageStep({ item, onProgress }: { item: MyItem; onProgress: () => Promise<void> }) {
  const [url, setUrl] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const launch = useAction<{ url: string }>();
  const timer = useRef<number | undefined>(undefined);
  const standard = item.package ? STANDARD_LABEL[item.package.standard] : "Package";

  // Content tells us when it saved something; reload the step shortly after.
  useEffect(() => {
    function onMessage(e: MessageEvent) {
      if (e.source !== frame.current?.contentWindow) return;
      const data = e.data as { sck?: string } | null;
      if (data?.sck !== "progress") return;
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void onProgress(), 600);
    }
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("message", onMessage);
      window.clearTimeout(timer.current);
    };
  }, [onProgress]);

  const start = () =>
    void launch.run(
      () => api.post<{ url: string }>(`/learn/items/${item.id}/launch`),
      (r) => setUrl(apiUrl(r.url)),
    );

  if (!url) {
    return (
      <div className="lx-launch">
        <p>
          {item.state === "done" ? "You have completed this module. You can open it again." : "This module opens here, in the course."}
        </p>
        <p className="muted small">
          {standard} · {item.package?.files} files
        </p>
        <ErrorNotice error={launch.error} />
        <Button size="lg" busy={launch.busy} onClick={start} icon="play">
          {item.state === "done" ? "Open again" : item.state === "in_progress" ? "Resume" : "Start module"}
        </Button>
      </div>
    );
  }
  return (
    <div className="lx-frame" ref={box}>
      <div className="lx-frame-bar">
        <span className="muted small">{item.score !== null ? `Score ${Math.round(item.score)}%` : "Progress is saved as you go."}</span>
        <Button variant="ghost" size="sm" onClick={() => void box.current?.requestFullscreen?.()}>
          Full screen
        </Button>
      </div>
      <iframe ref={frame} title={item.title} src={url} sandbox="allow-scripts allow-forms allow-popups allow-modals" allow="fullscreen" />
    </div>
  );
}
