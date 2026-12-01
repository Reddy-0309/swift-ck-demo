import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import type { VersionDetail } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Coverage } from "../../ui/Coverage";
import { Icon } from "../../ui/icons";
import { Button, ErrorNotice, Field, Modal, Notice, PageHeader, Pill, RiskPill, StatusPill, Tabs, formatDate, useToast } from "../../ui/kit";
import { ContentTab } from "./knowledge/ContentTab";
import { HistoryTab } from "./knowledge/HistoryTab";
import { LanguagesTab } from "./knowledge/LanguagesTab";
import { MediaTab } from "./knowledge/MediaTab";

type Tab = "content" | "languages" | "media" | "history";

function PublishModal({ version, onClose, onDone }: { version: VersionDetail; onClose: () => void; onDone: () => void }) {
  const [risk, setRisk] = useState<string>(version.risk_class ?? "");
  const [dist, setDist] = useState<string>(version.distribution_class);
  const [note, setNote] = useState("");
  const action = useAction();
  const toast = useToast();
  return (
    <Modal
      open
      title="Approve and publish"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            busy={action.busy}
            onClick={() =>
              void action.run(
                () => api.post(`/versions/${version.id}/publish`, { risk_class: risk || null, distribution_class: dist, note }),
                () => {
                  toast("Published");
                  onDone();
                  onClose();
                },
              )
            }
          >
            Publish
          </Button>
        </>
      }
    >
      <div className="stack">
        <Notice>Publishing makes this wording the approved procedure. You cannot publish something you drafted yourself. Published wording is never edited; a change becomes a new version.</Notice>
        <Field label="Risk class" hint="Safety-critical guidance needs an independent hazard check for every language.">
          <select value={risk} onChange={(e) => setRisk(e.target.value)}>
            <option value="">Not classified (treated as safety-critical)</option>
            <option value="LOW">Low risk</option>
            <option value="MEDIUM">Medium risk</option>
            <option value="HIGH">Safety-critical</option>
          </select>
        </Field>
        <Field label="Who may see it" hint="Named-roles-only guidance is never put in packages. It is served live, and only to roles it names.">
          <select value={dist} onChange={(e) => setDist(e.target.value)}>
            <option value="general">All permitted roles (can ship in a package)</option>
            <option value="restricted">Named roles only (live service only)</option>
          </select>
        </Field>
        <Field label="Note for the record">
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

function ReasonModal({ title, verb, tone, onClose, onSubmit, help }: { title: string; verb: string; tone?: "danger"; onClose: () => void; onSubmit: (reason: string) => Promise<unknown>; help: string }) {
  const [reason, setReason] = useState("");
  const action = useAction();
  return (
    <Modal
      open
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button variant={tone === "danger" ? "danger" : "primary"} busy={action.busy} disabled={!reason.trim()} onClick={() => void action.run(() => onSubmit(reason.trim()), onClose)}>
            {verb}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p>{help}</p>
        <Field label="Reason">
          <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export default function KnowledgeDetail() {
  const { versionId = "" } = useParams();
  const navigate = useNavigate();
  const { can } = useSession();
  const toast = useToast();
  const detail = useQuery(() => api.get<VersionDetail>(`/versions/${versionId}`), [versionId]);
  const [tab, setTab] = useState<Tab>("content");
  const [dialog, setDialog] = useState<null | "publish" | "return" | "withdraw">(null);
  const action = useAction();
  const v = detail.data;

  if (detail.error && !v) {
    return (
      <div className="page">
        <ErrorNotice error={detail.error} />
        <Link to="/knowledge">Back to knowledge</Link>
      </div>
    );
  }
  if (!v) return <div className="page"><p className="muted">Loading…</p></div>;

  const reload = () => void detail.reload();
  const run = (fn: () => Promise<unknown>, message: string, then?: () => void) =>
    void action.run(fn, () => {
      toast(message);
      reload();
      then?.();
    });

  const canEdit = v.state === "draft" && can("draft.edit");
  const sibling = v.siblings.find((s) => s.version !== v.version && (s.state === "draft" || s.state === "in_review"));

  return (
    <div className="page">
      <PageHeader
        crumbs={
          <span className="crumbs">
            <Link to="/knowledge">Knowledge</Link> / {v.object_key}
          </span>
        }
        title={v.title}
        subtitle={
          <span className="row" style={{ flexWrap: "wrap", gap: 8 }}>
            <StatusPill state={v.state} />
            <span>Version {v.version}</span>
            {v.state === "published" && <RiskPill risk={v.risk_class} />}
            {v.state === "published" && <Pill tone={v.distribution_class === "restricted" ? "violet" : "gray"}>{v.distribution_class === "restricted" ? "Named roles only" : "All permitted roles"}</Pill>}
            <Coverage languages={v.languages} />
          </span>
        }
        actions={
          <>
            {v.state === "draft" && can("draft.edit") && (
              <>
                <Button variant="ghost" onClick={() => run(() => api.del(`/versions/${v.id}`), "Draft discarded", () => navigate("/knowledge"))}>
                  Discard
                </Button>
                <Button busy={action.busy} onClick={() => run(() => api.post(`/versions/${v.id}/submit`), "Submitted for review")}>
                  Submit for review
                </Button>
              </>
            )}
            {v.state === "in_review" && can("version.review") && (
              <>
                <Button variant="secondary" onClick={() => setDialog("return")}>
                  Return to draft
                </Button>
                <Button onClick={() => setDialog("publish")}>Approve and publish</Button>
              </>
            )}
            {v.state === "published" && can("version.review") && (
              <Button variant="danger" onClick={() => setDialog("withdraw")}>
                Withdraw
              </Button>
            )}
            {v.state === "published" && can("draft.edit") && !sibling && (
              <Button variant="secondary" onClick={() => run(() => api.post<{ id: string }>(`/versions/${v.id}/new-version`).then((r) => navigate(`/knowledge/${r.id}`)), "New draft version created")}>
                Revise
              </Button>
            )}
          </>
        }
      />
      <ErrorNotice error={action.error} />
      {v.state === "suspended" && <Notice tone="warn">The source document changed after this was approved, so the guide is suspended and no longer answers. Revise it against the new source and publish again.</Notice>}
      {v.state === "withdrawn" && <Notice tone="warn">Withdrawn: {v.state_reason || "no reason recorded"}. Workers receive no answer from this version, and media made from it is marked out of date.</Notice>}
      {v.state === "draft" && v.uncertain_blocks > 0 && <Notice tone="warn">{v.uncertain_blocks} blocks have wording the system could not read with confidence. Settle each one before submitting.</Notice>}
      {sibling && v.state === "published" && (
        <Notice>
          A newer version is in progress. <Link to={`/knowledge/${sibling.id}`}>Open version {sibling.version}</Link>
        </Notice>
      )}
      <div className="split-meta small muted" style={{ margin: "4px 0 12px" }}>
        {v.author && <>Drafted by {v.author}. </>}
        {v.approver && <>Approved by {v.approver} on {formatDate(v.approved_at, false)}. </>}
        {v.source && <>Source: {v.source.title} (revision {v.source.revision}).</>}
      </div>
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "content", label: "Content" },
          { id: "languages", label: "Languages", count: v.variants.length },
          { id: "media", label: "Media" },
          { id: "history", label: "History" },
        ]}
      />
      {tab === "content" && <ContentTab version={v} editable={canEdit} onSaved={reload} />}
      {tab === "languages" && <LanguagesTab version={v} onChanged={reload} />}
      {tab === "media" && <MediaTab version={v} />}
      {tab === "history" && <HistoryTab version={v} />}

      {dialog === "publish" && <PublishModal version={v} onClose={() => setDialog(null)} onDone={reload} />}
      {dialog === "return" && (
        <ReasonModal
          title="Return to draft"
          verb="Return"
          help="The author gets the draft back with your reason. Nothing is published."
          onClose={() => setDialog(null)}
          onSubmit={(reason) => api.post(`/versions/${v.id}/return`, { reason }).then(reload)}
        />
      )}
      {dialog === "withdraw" && (
        <ReasonModal
          title="Withdraw this guide"
          verb="Withdraw"
          tone="danger"
          help="Workers stop receiving this guide immediately. Packages that still carry it are flagged as out of date, and any media made from it is marked stale."
          onClose={() => setDialog(null)}
          onSubmit={(reason) => api.post(`/versions/${v.id}/withdraw`, { reason }).then(reload)}
        />
      )}
      <p className="small" style={{ marginTop: 24 }}>
        <Icon name="info" size={14} /> <span className="muted">Published wording is immutable. Every action on this page is written to the audit trail.</span>
      </p>
    </div>
  );
}
