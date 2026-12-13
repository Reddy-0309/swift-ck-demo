import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import { CONTEXT_LABELS } from "../../lib/labels";
import type { Answer, ContextOptions, Language, MediaRef } from "../../lib/types";
import { isLanguage } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { useField } from "../../layouts/FieldLayout";
import { Icon } from "../../ui/icons";
import { ErrorNotice } from "../../ui/kit";
import { FieldAnswer } from "./FieldAnswer";

const CONTRACT = "0.1-demo";

function newId(): string {
  return (crypto.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/-/g, "");
}

/** Guidance for a task (with optional situation and equipment) or for a typed question. */
export default function FieldGuide() {
  const { user } = useSession();
  const { t, language, setLanguage } = useField();
  const [params, setParams] = useSearchParams();
  const task = params.get("task");
  const situation = params.get("situation");
  const asset = params.get("asset");
  const query = params.get("q");
  const labels = CONTEXT_LABELS[language];

  const [options, setOptions] = useState<ContextOptions | null>(null);
  const [response, setResponse] = useState<Answer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const lastKey = useRef("");
  const key = JSON.stringify([task, situation, asset, query, language]);

  useEffect(() => {
    api.get<ContextOptions>("/knowledge/context-options").then(setOptions, setError);
  }, []);

  const entry = options?.tasks.find((x) => x.code === task);
  // Situations and equipment are offered only where this worker's guides use them.
  const situations = (options?.catalogue.situation ?? []).filter((s) => entry?.situations.includes(s.code));
  const assets = options?.catalogue.asset ?? [];
  const needsEquipment = !!entry?.needs_equipment;
  const showSituations = !!task && situations.length > 0;

  // One request per distinct context, made when the worker changes the context.
  useEffect(() => {
    if (!user || (!task && !query) || lastKey.current === key) return;
    if (task && !options) return; // wait to learn whether this task needs equipment first
    if (needsEquipment && !asset) {
      setResponse(null);
      return;
    }
    lastKey.current = key;
    setBusy(true);
    setError(null);
    api
      .post<Answer>("/knowledge/resolve", {
        contract_version: CONTRACT,
        tenant_id: user.tenant_id,
        request_id: newId(),
        language,
        task_id: task,
        situation_code: situation,
        asset_id: asset,
        query,
        host_app_id: "field-app",
        host_version: "1.0.0",
      })
      .then(setResponse, (e) => {
        setResponse(null);
        setError(e);
      })
      .finally(() => setBusy(false));
  }, [key, user, task, situation, asset, query, language, options, needsEquipment]);


  /** Languages in which this role has approved guidance, so an unavailable language offers the others. */
  const alternatives: Language[] =
    response?.reason === "language_not_approved"
      ? (options?.languages.filter((l) => l.has_approved_content && l.code !== language && isLanguage(l.code)).map((l) => l.code as Language) ?? [])
      : [];

  function choose(name: "situation" | "asset", value: string | null) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  }

  function recordMedia(ref: MediaRef, eventName: "media.opened" | "media.played") {
    if (!user || response?.outcome !== "answer") return;
    void api
      .post("/events", {
        event_name: eventName,
        schema_version: CONTRACT,
        event_id: newId(),
        tenant: user.tenant_id,
        actor: user.actor,
        timestamp: new Date().toISOString(),
        context: { task_id: task, media_type: ref.type },
        object_id: response.object_id,
        object_version: response.object_version,
        language,
        outcome: "ok",
        channel: "field-app",
      })
      .catch(() => undefined); // usage tracking never blocks the worker
  }

  if (!task && !query) return <Navigate to="/field" replace />;

  return (
    <>
      <Link to="/field" className="row small" style={{ marginBottom: 12 }}>
        <Icon name="chevronLeft" size={16} />
        {t.back}
      </Link>
      <h1>{task ? (labels[task] ?? options?.tasks.find((x) => x.code === task)?.label ?? task) : `“${query ?? ""}”`}</h1>

      {task && showSituations && (
        <>
          <p className="question">{t.situationQuestion}</p>
          <div className="chips">
            <button type="button" className="chip" aria-pressed={!situation} onClick={() => choose("situation", null)}>
              {t.normal}
            </button>
            {situations.map((s) => (
              <button key={s.code} type="button" className="chip" aria-pressed={situation === s.code} onClick={() => choose("situation", s.code)}>
                {labels[s.code] ?? s.label}
              </button>
            ))}
          </div>
        </>
      )}

      {needsEquipment && (
        <>
          <p className="question">{t.whichEquipment}</p>
          <div className="chips">
            {assets.map((a) => (
              <button key={a.code} type="button" className="chip" aria-pressed={asset === a.code} onClick={() => choose("asset", a.code)}>
                {labels[a.code] ?? a.label}
              </button>
            ))}
          </div>
        </>
      )}

      <ErrorNotice error={error} />
      {busy && !response && <p className="muted">…</p>}
      {response && (!needsEquipment || asset) && <FieldAnswer response={response} language={language} onMedia={recordMedia} alternatives={alternatives} onLanguage={setLanguage} />}
      {task && <RelatedLearning task={task} />}
    </>
  );
}

interface RelatedStep {
  course_id: string;
  course_title: string;
  item_id: string;
  item_title: string;
  done: boolean;
}

/** "Learn" beside "do": the steps in the worker's own courses that teach this task. */
function RelatedLearning({ task }: { task: string }) {
  const steps = useQuery(() => api.get<RelatedStep[]>(`/learn/by-task/${encodeURIComponent(task)}`), [task]);
  const list = steps.data ?? [];
  if (list.length === 0) return null;
  return (
    <section className="lx-related" aria-label="Learn more">
      <h2>Learn more</h2>
      <ul>
        {list.map((s) => (
          <li key={s.item_id}>
            <Link to={`/field/course/${s.course_id}/${s.item_id}`}>
              <Icon name="course" size={18} />
              <span>
                <strong>{s.item_title}</strong>
                <span className="muted small">{s.course_title}</span>
              </span>
              {s.done ? <span className="pill pill-green">Done</span> : <Icon name="chevronRight" size={16} />}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
