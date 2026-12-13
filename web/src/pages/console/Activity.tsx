import { useMemo, useState } from "react";
import { api } from "../../lib/api";
import type { AuditRow } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { Empty, ErrorNotice, PageHeader, Panel, SearchInput, formatDate, usePaged } from "../../ui/kit";

export default function Activity() {
  const audit = useQuery(() => api.get<AuditRow[]>("/audit?limit=500"), []);
  const [query, setQuery] = useState("");
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (audit.data ?? []).filter((r) => !q || `${r.action} ${r.actor ?? ""} ${r.entity_type} ${JSON.stringify(r.details)}`.toLowerCase().includes(q));
  }, [audit.data, query]);
  const { rows: page, pager } = usePaged(rows, 25);
  return (
    <div className="page">
      <PageHeader title="Activity" subtitle="The append-only record of every change. Entries cannot be edited or removed." />
      <ErrorNotice error={audit.error} />
      <div className="toolbar">
        <SearchInput value={query} onChange={setQuery} placeholder="Search by person or action" />
      </div>
      <Panel flush>
        {rows.length === 0 ? (
          <Empty title={audit.loading ? "Loading…" : "Nothing matches"} />
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Who</th>
                  <th>What</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {page.map((r) => (
                  <tr key={r.id}>
                    <td className="small nowrap">{formatDate(r.at)}</td>
                    <td className="small">{r.actor ?? "System"}</td>
                    <td className="small">
                      <strong>{r.action.replace(/[._]/g, " ")}</strong>
                      <span className="muted" style={{ display: "block" }}>{r.entity_type}</span>
                    </td>
                    <td className="small muted">
                      {Object.entries(r.details)
                        .filter(([k, v]) => typeof v !== "object" && k !== "snapshot" && v !== null && v !== "")
                        .slice(0, 4)
                        .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
                        .join(" · ")}
                    </td>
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
