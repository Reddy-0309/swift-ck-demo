import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../lib/api";
import type { VersionSummary } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { Coverage } from "../../ui/Coverage";
import { Empty, ErrorNotice, PageHeader, Panel, Pill, RiskPill, SearchInput, Segmented, StatusPill, timeAgo, usePaged } from "../../ui/kit";

type Filter = "all" | "live" | "progress" | "closed";

export default function KnowledgeList() {
  const [params] = useSearchParams();
  const versions = useQuery(() => api.get<VersionSummary[]>("/versions"), []);
  const [query, setQuery] = useState(params.get("q") ?? "");
  const [filter, setFilter] = useState<Filter>("all");

  // One row per guide: its latest version.
  const rows = useMemo(() => {
    const latest = new Map<string, VersionSummary>();
    for (const v of versions.data ?? []) {
      const cur = latest.get(v.object_id);
      if (!cur || v.version > cur.version) latest.set(v.object_id, v);
    }
    const q = query.trim().toLowerCase();
    return [...latest.values()]
      .filter((v) => {
        if (filter === "live" && v.state !== "published") return false;
        if (filter === "progress" && !["draft", "in_review", "suspended"].includes(v.state)) return false;
        if (filter === "closed" && !["withdrawn", "superseded"].includes(v.state)) return false;
        return !q || `${v.title} ${v.object_key}`.toLowerCase().includes(q);
      })
      .sort((a, b) => a.object_key.localeCompare(b.object_key));
  }, [versions.data, query, filter]);
  const { rows: page, pager } = usePaged(rows, 20);

  return (
    <div className="page">
      <PageHeader title="Knowledge" subtitle="Every guide for this client: where it stands, how risky it is, and in which languages it is approved." />
      <ErrorNotice error={versions.error} />
      <div className="toolbar">
        <SearchInput value={query} onChange={setQuery} placeholder="Search guides" />
        <Segmented
          label="Show"
          value={filter}
          onChange={setFilter}
          options={[
            { id: "all", label: "All" },
            { id: "live", label: "Live" },
            { id: "progress", label: "In progress" },
            { id: "closed", label: "Retired" },
          ]}
        />
      </div>
      <Panel flush>
        {versions.loading && !versions.data ? (
          <Empty title="Loading…" />
        ) : rows.length === 0 ? (
          <Empty title="No guides match">Upload a source document to create the first drafts, or change the filter.</Empty>
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Guide</th>
                  <th>Status</th>
                  <th>Risk</th>
                  <th>Who may see it</th>
                  <th>Languages</th>
                  <th>Updated</th>
                </tr>
              </thead>
              <tbody>
                {page.map((v) => (
                  <tr key={v.id}>
                    <td className="title-cell">
                      <Link to={`/knowledge/${v.id}`}>
                        <strong>{v.title}</strong>
                      </Link>
                      <span className="muted small" style={{ display: "block" }}>
                        {v.object_key} · v{v.version}
                      </span>
                    </td>
                    <td>
                      <StatusPill state={v.state} />
                      {v.uncertain_blocks > 0 && v.state !== "published" && <span className="small muted"> · {v.uncertain_blocks} flagged</span>}
                    </td>
                    <td>
                      <RiskPill risk={v.state === "published" ? v.risk_class : null} />
                    </td>
                    <td>
                      <Pill tone={v.distribution_class === "restricted" ? "violet" : "gray"}>{v.distribution_class === "restricted" ? "Named roles only" : "All permitted roles"}</Pill>
                    </td>
                    <td>
                      <Coverage languages={v.languages} />
                    </td>
                    <td className="small muted nowrap">{timeAgo(v.published_at ?? v.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {pager}
      </Panel>
    </div>
  );
}
