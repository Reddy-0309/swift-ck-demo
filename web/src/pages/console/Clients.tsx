import { useNavigate } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { PortfolioRow } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { ErrorNotice, PageHeader, Panel, Pill, Stat, timeAgo } from "../../ui/kit";

export default function Clients() {
  const navigate = useNavigate();
  const { setOrg } = useSession();
  const portfolio = useQuery(() => api.get<{ organisations: PortfolioRow[] }>("/portfolio"), []);
  const rows = portfolio.data?.organisations ?? [];
  const totals = rows.reduce(
    (t, r) => ({ live: t.live + r.counts.live, views: t.views + r.views_30d, modules: t.modules + r.modules, ready: t.ready + r.ready_modules }),
    { live: 0, views: 0, modules: 0, ready: 0 },
  );

  function open(key: string, to: string) {
    setOrg(key);
    navigate(to);
  }

  return (
    <div className="page">
      <PageHeader title="Clients" subtitle="Every organisation Swift builds e-learning for, and how ready its guidance is." />
      <ErrorNotice error={portfolio.error} />
      {rows.length > 0 && (
        <div className="stats">
          <Stat value={rows.length} label="Client organisations" />
          <Stat value={`${totals.ready}/${totals.modules}`} label="Course modules with live guides" />
          <Stat value={totals.live} label="Live guides" />
          <Stat value={totals.views.toLocaleString()} label="Guide requests, last 30 days" />
        </div>
      )}
      <Panel flush>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Client</th>
                <th>Delivery</th>
                <th>Modules ready</th>
                <th>Live guides</th>
                <th>Requests (30 days)</th>
                <th>Package</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className="clickable" onClick={() => open(r.key, "/programmes")}>
                  <td className="title-cell">
                    <span className="row">
                      <span className="client-dot" style={{ background: r.colour }} />
                      <span>
                        <strong>{r.name}</strong>
                        <span className="muted small" style={{ display: "block" }}>
                          {r.industry} · {r.workforce} learners
                        </span>
                      </span>
                    </span>
                  </td>
                  <td>
                    <Pill tone={r.delivery_model === "B" ? "violet" : "blue"}>{r.delivery_model === "B" ? "Live service" : "Package"}</Pill>
                  </td>
                  <td className="num">
                    {r.ready_modules}/{r.modules}
                  </td>
                  <td className="num">
                    {r.counts.live}
                    {r.counts.in_progress > 0 && <span className="muted small"> (+{r.counts.in_progress} in progress)</span>}
                  </td>
                  <td className="num">{r.views_30d.toLocaleString()}</td>
                  <td className="small">{r.latest_package ? `v${r.latest_package.package_version} · ${timeAgo(r.latest_package.generated_at)}` : <span className="muted">{r.delivery_model === "B" ? "Not needed" : "None yet"}</span>}</td>
                  <td>
                    <Icon name="chevronRight" size={16} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
