import { useSession } from "../../app/session";
import { api, downloadFile } from "../../lib/api";
import type { OrgOverview, PackageRow } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, Empty, ErrorNotice, Notice, PageHeader, Panel, Pill, formatDate, useToast } from "../../ui/kit";

export default function Packages() {
  const { can } = useSession();
  const packages = useQuery(() => api.get<PackageRow[]>("/packages"), []);
  const org = useQuery(() => api.get<OrgOverview>("/orgs/current"), []);
  const action = useAction();
  const toast = useToast();
  const rows = packages.data ?? [];
  const live = org.data?.delivery_model === "B";

  return (
    <div className="page">
      <PageHeader
        title="Packages"
        subtitle="A package is the set of approved, general-audience guides a client installs in its own app. Use it when the app cannot call a live service."
        actions={
          can("package.export") ? (
            <Button
              busy={action.busy}
              onClick={() =>
                void action.run(() => api.post("/packages"), () => {
                  toast("New package issued");
                  void packages.reload();
                })
              }
            >
              <Icon name="package" size={16} />
              Issue new package
            </Button>
          ) : undefined
        }
      />
      <ErrorNotice error={packages.error ?? action.error} />
      {live && <Notice>This client uses the live service, so its app asks for an answer each time and does not install a package. Issue one only if the client also wants an offline copy.</Notice>}
      <Notice>
        Packages hold approved general guidance only. Guides marked “named roles only” are never exported. They are served live to the roles they name. Each package says which guides it carries, so a later withdrawal can be traced to every app still running it.
      </Notice>
      <Panel flush>
        {packages.loading && !packages.data ? (
          <Empty title="Loading…" />
        ) : rows.length === 0 ? (
          <Empty title="No package issued yet">Issue the first package once at least one general guide is live.</Empty>
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Issued</th>
                  <th>Guides</th>
                  <th>Languages</th>
                  <th>Checksum</th>
                  <th><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p, i) => (
                  <tr key={p.id}>
                    <td className="num">
                      <strong>v{p.package_version}</strong> {i === 0 && <Pill tone="green">Latest</Pill>}
                    </td>
                    <td className="small">
                      {formatDate(p.generated_at)}
                      <span className="muted" style={{ display: "block" }}>by {p.manifest.generated_by}</span>
                    </td>
                    <td className="small">
                      {p.manifest.objects.map((o) => (
                        <div key={o.object_key}>{o.object_key.split(".").slice(1).join(".").replace(/-/g, " ")}</div>
                      ))}
                    </td>
                    <td className="small">{p.manifest.languages.join(", ")}</td>
                    <td>
                      <code title={p.sha256}>{p.sha256.slice(0, 12)}…</code>
                    </td>
                    <td>
                      {can("package.download") && (
                        <Button size="sm" variant="secondary" icon="download" onClick={() => void downloadFile(`/packages/${p.id}/download`, `swift-knowledge-v${p.package_version}.zip`)}>
                          Download
                        </Button>
                      )}
                    </td>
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
