import { Link } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { Overview } from "../../lib/lms";
import type { OrgOverview, VersionSummary } from "../../lib/types";
import { LANGUAGE_NAMES, isLanguage } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { Icon, type IconName } from "../../ui/icons";
import { Empty, ErrorNotice, PageHeader, Panel, Pill, Stat, timeAgo } from "../../ui/kit";

interface Item {
  id: string;
  kind: "review" | "translation" | "draft" | "suspended";
  title: string;
  detail: string;
  href: string;
  at: string;
}

const KIND: Record<Item["kind"], [string, IconName, "amber" | "blue" | "red" | undefined]> = {
  review: ["Review", "check", "amber"],
  translation: ["Language", "globe", "blue"],
  draft: ["Draft", "edit", undefined],
  suspended: ["Suspended", "alert", "red"],
};

function inboxOf(versions: VersionSummary[], can: (c: string) => boolean): Item[] {
  const out: Item[] = [];
  for (const v of versions) {
    const href = `/knowledge/${v.id}`;
    if (v.state === "in_review" && can("version.review")) {
      out.push({ id: v.id, kind: "review", title: v.title, detail: v.uncertain_blocks ? `${v.uncertain_blocks} wording flags to settle` : "Ready for expert review", href, at: v.submitted_at ?? v.created_at });
    } else if (v.state === "draft" && can("draft.edit")) {
      out.push({ id: v.id, kind: "draft", title: v.title, detail: v.uncertain_blocks ? `${v.uncertain_blocks} flagged blocks` : "Draft not yet submitted", href, at: v.created_at });
    } else if (v.state === "suspended") {
      out.push({ id: v.id, kind: "suspended", title: v.title, detail: "Source changed. Re-approval needed", href, at: v.created_at });
    }
    if (v.state === "published") {
      const waiting = v.languages.filter(([l, s]) => l !== "en" && s !== "approved");
      if (waiting.length && (can("language.approve") || can("hazard.check"))) {
        out.push({ id: `${v.id}-t`, kind: "translation", title: v.title, detail: `${waiting.map(([l]) => (isLanguage(l) ? LANGUAGE_NAMES[l].english : l)).join(", ")} waiting for approval`, href, at: v.published_at ?? v.created_at });
      }
    }
  }
  return out.sort((a, b) => b.at.localeCompare(a.at));
}

/** ", Priya" for a personal name; nothing for a shared role account such as "Platform Admin". */
function firstName(display: string | undefined): string {
  const first = display?.replace(/\s*\(.*\)/, "").split(" ")[0] ?? "";
  return first && first !== "Platform" ? `, ${first}` : "";
}

export default function Home() {
  const { user, can, currentOrg } = useSession();
  const org = useQuery(() => api.get<OrgOverview>("/orgs/current"), []);
  const versions = useQuery(() => api.get<VersionSummary[]>("/versions"), []);
  const learning = useQuery(() => (can("lms.report") ? api.get<Overview>("/lms/reports/overview") : Promise.resolve(null)), []);
  const inbox = versions.data ? inboxOf(versions.data, can) : [];
  const o = org.data;
  const readyModules = o?.programmes.reduce((n, p) => n + p.ready_modules, 0) ?? 0;
  const modules = o?.programmes.reduce((n, p) => n + p.modules.length, 0) ?? 0;
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";

  return (
    <div className="page">
      <PageHeader
        title={`${greeting}${firstName(user?.display_name)}`}
        subtitle={currentOrg ? `${currentOrg.name} · ${currentOrg.industry}` : undefined}
      />
      <ErrorNotice error={org.error ?? versions.error} />
      {o && (
        <div className="stats">
          <Stat value={o.counts.live} label="Live guides" sub={`${o.counts.in_progress} in progress`} />
          <Stat value={`${readyModules}/${modules}`} label="Course modules with live guides" />
          <Stat value={o.counts.scenarios} label="Practice scenarios" />
          <Stat value={o.latest_package ? `v${o.latest_package.package_version}` : o.delivery_model === "B" ? "Live" : "None"} label={o.delivery_model === "B" ? "Delivery: live service" : "Latest package"} sub={o.latest_package ? timeAgo(o.latest_package.generated_at) : undefined} />
        </div>
      )}
      <div className="stack">
        <Panel title="Waiting for you" actions={inbox.length > 0 ? <Pill tone="blue">{inbox.length}</Pill> : undefined} flush>
          {versions.loading && !versions.data ? (
            <Empty title="Loading…" />
          ) : inbox.length === 0 ? (
            <Empty title="You're all caught up">Nothing needs your action right now.</Empty>
          ) : (
            <ul className="inbox">
              {inbox.slice(0, 12).map((item) => {
                const [label, icon, tone] = KIND[item.kind];
                return (
                  <li key={item.id}>
                    <Link to={item.href}>
                      <Icon name={icon} />
                      <span className="what">
                        <strong>{item.title}</strong>
                        <span>{item.detail}</span>
                      </span>
                      <Pill tone={tone}>{label}</Pill>
                      <span className="muted small nowrap">{timeAgo(item.at)}</span>
                      <Icon name="chevronRight" size={16} />
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
        {learning.data && (learning.data.courses > 0 || learning.data.drafts > 0) && (
          <Panel title="Learning" actions={<Link to="/learning" className="small">Open learning</Link>}>
            <div className="home-learning">
              <Stat value={`${learning.data.completion_rate}%`} label="Course completion" sub={`${learning.data.completed} of ${learning.data.enrolments} enrolments`} />
              <Stat value={learning.data.overdue} label="Overdue" sub={learning.data.overdue ? "Needs a nudge" : "All on track"} />
              <Stat value={learning.data.avg_score === null ? "—" : `${Math.round(learning.data.avg_score)}%`} label="Average score" sub={`${learning.data.certificates} certificates`} />
            </div>
          </Panel>
        )}
        {o && o.programmes.length > 0 && (
          <Panel title="Programmes" actions={<Link to="/programmes" className="small">Open programmes</Link>} flush>
            <ul className="inbox">
              {o.programmes.map((p) => (
                <li key={p.id}>
                  <Link to="/programmes">
                    <span className="client-dot" style={{ background: o.colour }} />
                    <span className="what">
                      <strong>{p.title}</strong>
                      <span>{p.lms_note}</span>
                    </span>
                    <span className="ready-bar small-bar hide-m" aria-hidden="true">
                      {p.modules.map((m) => (
                        <span key={m.id} className={`seg ${m.status}`} />
                      ))}
                    </span>
                    <span className="muted small nowrap">
                      {p.ready_modules}/{p.modules.length} modules ready
                    </span>
                    <Icon name="chevronRight" size={16} />
                  </Link>
                </li>
              ))}
            </ul>
          </Panel>
        )}
      </div>
    </div>
  );
}
