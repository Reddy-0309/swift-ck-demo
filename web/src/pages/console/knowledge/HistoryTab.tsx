import { api } from "../../../lib/api";
import type { AuditRow, VersionDetail } from "../../../lib/types";
import { useQuery } from "../../../lib/useApi";
import { useSession } from "../../../app/session";
import { Empty, ErrorNotice, Panel, formatDate } from "../../../ui/kit";

const NAMES: Record<string, string> = {
  "version.drafted": "Drafted from the source document",
  "version.edited": "Draft edited",
  "version.submitted": "Submitted for review",
  "version.returned": "Returned to the author",
  "version.published": "Approved and published",
  "version.withdrawn": "Withdrawn",
  "version.superseded": "Replaced by a newer version",
  "version.suspended": "Suspended after the source changed",
  "translation.drafted": "Translation drafted",
  "translation.reviewed": "Translation reviewed",
  "translation.hazard_checked": "Safety check recorded",
  "translation.approved": "Translation approved",
  "media.created": "Media created",
  "media.approved": "Media approved",
};

export function HistoryTab({ version }: { version: VersionDetail }) {
  const { can } = useSession();
  const allowed = can("audit.view");
  const audit = useQuery(() => (allowed ? api.get<AuditRow[]>(`/versions/${version.id}/audit`) : Promise.resolve([] as AuditRow[])), [version.id, allowed]);
  if (!allowed) return <Empty title="History is for auditors and Swift staff" />;
  return (
    <Panel title="Who did what, and when" flush>
      <ErrorNotice error={audit.error} />
      {(audit.data ?? []).length === 0 ? (
        <Empty title={audit.loading ? "Loading…" : "No events yet"} />
      ) : (
        <ol className="timeline">
          {(audit.data ?? []).map((e) => (
            <li key={e.id}>
              <strong>{NAMES[e.action] ?? e.action.replace(/[._]/g, " ")}</strong>
              <span className="muted small">
                {" "}
                {e.actor ?? "System"} · {formatDate(e.at)}
              </span>
              {typeof e.details.reason === "string" && <p className="small">{e.details.reason}</p>}
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
