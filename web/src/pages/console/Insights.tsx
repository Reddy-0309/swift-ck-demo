import { Link } from "react-router-dom";
import { useState } from "react";
import { api } from "../../lib/api";
import { LANGUAGE_NAMES, isLanguage, type ContextOptions } from "../../lib/types";
import { useSession } from "../../app/session";
import type { Overview } from "../../lib/lms";
import { useQuery } from "../../lib/useApi";
import { Notice, ErrorNotice, PageHeader, Panel, Pill, Stat, formatDate } from "../../ui/kit";

interface Row {
  keys: Record<string, string>;
  value: number;
  denominator: number | null;
  rate: number | null;
  suppressed: boolean;
}
interface Indicator {
  id: string;
  title: string;
  description: string;
  sql: string;
  denominator_label: string;
  total: number;
  denominator_total: number;
  rows: Row[];
  suppressed_cells: number;
  min_cell_size: number;
}
interface Dashboard {
  data_label: string;
  generated_at: string;
  indicators: Indicator[];
  review_turnaround: { median_minutes: number | null; count: number; description: string };
  reconciliation: { all_match: boolean; checks: { indicator: string; dashboard_total: number; raw_count: number; match: boolean }[] };
  caveats: string[];
}

const REASON: Record<string, string> = {
  situation_not_covered: "No approved guide for this situation",
  language_not_approved: "Guide exists but not approved in the worker's language",
  no_applicable_object: "No approved guide for this task",
  no_confident_match: "Nothing matched the question closely enough",
  context_insufficient: "More detail was needed",
  not_permitted: "The worker's role may not see it",
};
const OUTCOME: Record<string, string> = { answer: "Answered", abstain: "No answer", need_context: "Needed more detail", not_permitted: "Not permitted" };

function label(keys: Record<string, string>, names: Record<string, string>): string {
  return Object.entries(keys)
    .map(([k, v]) => {
      if (k === "language" && isLanguage(v)) return LANGUAGE_NAMES[v].english;
      if (k === "reason") return REASON[v] ?? v.replace(/_/g, " ");
      if (k === "outcome") return OUTCOME[v] ?? v;
      if (k === "task" || k === "rule") return names[v] ?? v;
      if (k === "object") return v.split(".").slice(1).join(".").replace(/-/g, " ");
      if (k === "version") return `v${v}`;
      return v;
    })
    .join(" · ");
}

function Bars({ ind, names, tone = "var(--blue)" }: { ind: Indicator; names: Record<string, string>; tone?: string }) {
  const max = Math.max(1, ...ind.rows.map((r) => r.value));
  return (
    <ul className="bars" style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {ind.rows.map((r, i) => (
        <li key={i} style={{ display: "grid", gridTemplateColumns: "minmax(140px, 38%) 1fr auto", gap: 12, alignItems: "center", padding: "5px 0" }}>
          <span className="small" style={{ overflowWrap: "anywhere" }}>{label(r.keys, names)}</span>
          <span style={{ background: "var(--line-soft)", borderRadius: 4, height: 10, overflow: "hidden" }} aria-hidden="true">
            {!r.suppressed && <span style={{ display: "block", height: "100%", width: `${(r.value / max) * 100}%`, background: tone }} />}
          </span>
          <span className="small num nowrap">
            {r.suppressed ? <span className="muted" title={`Fewer than ${ind.min_cell_size}, hidden to protect individuals`}>&lt; {ind.min_cell_size}</span> : r.rate !== null ? `${Math.round(r.rate * 100)}% (${r.value}/${r.denominator})` : r.value.toLocaleString()}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Indicator({ ind, names, tone }: { ind: Indicator; names: Record<string, string>; tone?: string }) {
  const [sql, setSql] = useState(false);
  return (
    <Panel title={ind.title} actions={<span className="small muted">{ind.total.toLocaleString()} {ind.denominator_label}</span>}>
      <p className="small muted" style={{ marginBottom: 12 }}>{ind.description}</p>
      {ind.rows.length === 0 ? <p className="muted small">No data yet.</p> : <Bars ind={ind} names={names} tone={tone} />}
      <button type="button" className="link-btn small" style={{ marginTop: 12 }} onClick={() => setSql((s) => !s)} aria-expanded={sql}>
        {sql ? "Hide" : "Show"} how this is calculated
      </button>
      {sql && <pre className="mono" style={{ whiteSpace: "pre-wrap", background: "var(--bg)", padding: 10, borderRadius: 6, marginTop: 8 }}>{ind.sql}</pre>}
    </Panel>
  );
}

export default function Insights() {
  const dash = useQuery(() => api.get<Dashboard>("/analytics/dashboard"), []);
  const options = useQuery(() => api.get<ContextOptions>("/knowledge/context-options"), []);
  const names = Object.fromEntries((options.data?.catalogue.task ?? []).map((t) => [t.code, t.label]));
  const { can } = useSession();
  const learning = useQuery(() => (can("lms.report") ? api.get<Overview>("/lms/reports/overview") : Promise.resolve(null)), []);
  const d = dash.data;
  const by = (id: string) => d?.indicators.find((i) => i.id === id);
  const outcomes = by("retrieval_outcomes");
  const answered = outcomes?.rows.find((r) => r.keys.outcome === "answer")?.value ?? 0;
  const total = outcomes?.total ?? 0;
  const gaps = by("unresolved_gaps");
  const practice = by("practice_by_mode");

  return (
    <div className="page">
      <PageHeader title="Insights" subtitle="What learners asked for at work, what was missing, and how practice is going. Every figure can be traced to its calculation." />
      <ErrorNotice error={dash.error} />
      {d && (
        <>
          <Notice>{d.data_label}. Small counts are hidden so no individual can be picked out.</Notice>
          <div className="stats">
            <Stat value={total.toLocaleString()} label="Guidance requests" />
            <Stat value={total ? `${Math.round((answered / total) * 100)}%` : "—"} label="Answered with approved steps" />
            <Stat value={(gaps?.total ?? 0).toLocaleString()} label="Requests with no answer" sub="Each is a guide still to write or approve" />
            <Stat value={d.review_turnaround.median_minutes !== null ? `${Math.round(d.review_turnaround.median_minutes)} min` : "—"} label="Median expert review time" sub={`${d.review_turnaround.count} guides`} />
          </div>
          <div className="stack">
            {gaps && <Indicator names={names} ind={gaps} tone="var(--amber)" />}
            {by("requests_by_task") && <Indicator names={names} ind={by("requests_by_task")!} />}
            <div className="grid-2">
              {by("requests_by_language") && <Indicator names={names} ind={by("requests_by_language")!} />}
              {by("object_views") && <Indicator names={names} ind={by("object_views")!} tone="var(--green)" />}
            </div>
            <div className="grid-2">
              {practice && <Indicator names={names} ind={practice} tone="var(--violet)" />}
              {by("rule_accuracy_independent") && <Indicator names={names} ind={by("rule_accuracy_independent")!} tone="var(--violet)" />}
            </div>
            <div className="grid-2">
              {by("media_consumption") && <Indicator names={names} ind={by("media_consumption")!} />}
              {by("governance_events") && <Indicator names={names} ind={by("governance_events")!} />}
            </div>
            {learning.data && learning.data.by_course.some((c) => c.enrolled > 0) && (
              <Panel title="Learning and the job" actions={<Link to="/learning" className="small">Open learning</Link>} flush>
                <p className="muted small" style={{ margin: "12px 16px 0" }}>
                  Of the people who finished each course, how many opened one of its linked guides at work in the last 30 days.
                </p>
                <div className="table-wrap" tabIndex={0}>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Course</th>
                        <th>Completion</th>
                        <th>Linked guides</th>
                        <th>Finishers using guides</th>
                      </tr>
                    </thead>
                    <tbody>
                      {learning.data.by_course
                        .filter((c) => c.enrolled > 0)
                        .map((c) => (
                          <tr key={c.id}>
                            <td>{c.title}</td>
                            <td className="num">{c.completion_rate}%</td>
                            <td className="num">{c.linked_guides || "—"}</td>
                            <td className="num">{c.guide_use === null ? "—" : `${c.guide_use}%`}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </Panel>
            )}
            <Panel title="Do the dashboard figures match the raw events?">
              <p className="row" style={{ gap: 8, marginBottom: 8 }}>
                {d.reconciliation.all_match ? <Pill tone="green">All {d.reconciliation.checks.length} checks match</Pill> : <Pill tone="red">Mismatch found</Pill>}
                <span className="small muted">Generated {formatDate(d.generated_at)}</span>
              </p>
              <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                {d.caveats.map((c) => (
                  <li key={c}>{c}</li>
                ))}
              </ul>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
