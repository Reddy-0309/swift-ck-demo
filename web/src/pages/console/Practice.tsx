import { Link } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { ScenarioRow } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Empty, ErrorNotice, PageHeader, Panel } from "../../ui/kit";
import { LANGUAGE_NAMES, isLanguage } from "../../lib/types";

export default function Practice() {
  const { can, currentOrg } = useSession();
  const list = useQuery(() => api.get<ScenarioRow[]>("/scenarios"), [currentOrg?.key]);
  const rows = list.data ?? [];
  const manage = can("scenario.manage");
  return (
    <div className="page">
      <PageHeader
        title="Practice"
        subtitle="Decision scenarios workers try after reading a guide. Each answer is checked against the same approved steps."
        actions={manage ? <Link to="/practice/new" className="btn"><Icon name="plus" size={16} />New scenario</Link> : undefined}
      />
      <ErrorNotice error={list.error} />
      <Panel flush>
        {list.loading && !list.data ? (
          <Empty title="Loading…" />
        ) : rows.length === 0 ? (
          <Empty title="No scenarios yet">{manage ? "Write the first scenario from a live guide." : "Scenarios appear here once Swift writes them."}</Empty>
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Scenario</th>
                  <th>Guide it practises</th>
                  <th>Languages</th>
                  <th>Version</th>
                  {manage && <th><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.id}>
                    <td className="title-cell">
                      <strong>{s.title}</strong>
                      <span className="muted small" style={{ display: "block" }}>{s.task_id}</span>
                    </td>
                    <td className="small"><code>{s.linked_object_key}</code></td>
                    <td className="small">{s.languages.map((l) => (isLanguage(l) ? LANGUAGE_NAMES[l].english : l)).join(", ")}</td>
                    <td className="num">v{s.version}</td>
                    {manage && (
                      <td>
                        <Link to={`/practice/${s.id}`} className="btn btn-ghost btn-sm">Edit</Link>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
