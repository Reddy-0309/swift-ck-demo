import { useState } from "react";
import { Link } from "react-router-dom";
import { useSession } from "../../app/session";
import { api, downloadFile } from "../../lib/api";
import type { Source, VersionSummary } from "../../lib/types";
import { useAction, useQuery } from "../../lib/useApi";
import { Icon } from "../../ui/icons";
import { Button, Empty, ErrorNotice, Field, Modal, Notice, PageHeader, Panel, Pill, formatDate, useToast } from "../../ui/kit";

interface ExtractResult {
  method: string;
  error: string | null;
  drafts: VersionSummary[];
  rejected_blocks: number;
}

function UploadModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [rights, setRights] = useState(false);
  const [note, setNote] = useState("");
  const [synthetic, setSynthetic] = useState(false);
  const action = useAction();
  const toast = useToast();
  return (
    <Modal
      open
      title="Upload a client source document"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            busy={action.busy}
            disabled={!file || !rights || !note.trim()}
            onClick={() => {
              const form = new FormData();
              form.set("file", file!);
              form.set("rights_cleared", String(rights));
              form.set("rights_note", note.trim());
              form.set("synthetic", String(synthetic));
              void action.run(
                () => api.upload("/sources", form),
                () => {
                  toast("Source stored");
                  onDone();
                  onClose();
                },
              );
            }}
          >
            Upload
          </Button>
        </>
      }
    >
      <div className="stack">
        <Notice>Upload only documents the client has agreed Swift may use. The file is stored exactly as received, and every draft quotes it word for word.</Notice>
        <Field label="Document (Word, PDF, PowerPoint, Markdown or text)">
          <input type="file" accept=".docx,.pdf,.pptx,.md,.txt,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
        <label className="row" style={{ gap: 8 }}>
          <input type="checkbox" checked={rights} onChange={(e) => setRights(e.target.checked)} />
          <span>I confirm we have the right to use this document.</span>
        </label>
        <Field label="Where the rights come from" hint="For example: client agreement CL-2026-04, section 3.">
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <label className="row" style={{ gap: 8 }}>
          <input type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} />
          <span>This is sample content, not a real client procedure.</span>
        </label>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export default function Sources() {
  const { can } = useSession();
  const sources = useQuery(() => api.get<Source[]>("/sources"), []);
  const [uploading, setUploading] = useState(false);
  const [results, setResults] = useState<Record<string, ExtractResult>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const action = useAction<ExtractResult>();
  const toast = useToast();
  const rows = sources.data ?? [];

  function extract(s: Source) {
    setBusyId(s.id);
    void action.run(
      () => api.post<ExtractResult>(`/sources/${s.id}/extract`, { extractor: "heuristic" }),
      (r) => {
        setResults((m) => ({ ...m, [s.id]: r }));
        toast(r.drafts.length ? `${r.drafts.length} drafts created` : "No new drafts. Existing drafts already match this source");
      },
    ).finally(() => setBusyId(null));
  }

  return (
    <div className="page">
      <PageHeader
        title="Sources"
        subtitle="The client's own documents. Drafts are made from these and quote them word for word."
        actions={can("source.upload") ? <Button onClick={() => setUploading(true)}><Icon name="upload" size={16} />Upload document</Button> : undefined}
      />
      <ErrorNotice error={sources.error ?? action.error} />
      <Panel flush>
        {sources.loading && !sources.data ? (
          <Empty title="Loading…" />
        ) : rows.length === 0 ? (
          <Empty title="No source documents yet" action={can("source.upload") ? <Button onClick={() => setUploading(true)}>Upload the first document</Button> : undefined}>
            Start with the client's SOPs and the course brief.
          </Empty>
        ) : (
          <div className="table-wrap" tabIndex={0}>
            <table className="table">
              <thead>
                <tr>
                  <th>Document</th>
                  <th>Revision</th>
                  <th>Uploaded</th>
                  <th>Rights</th>
                  <th><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => {
                  const r = results[s.id];
                  return (
                    <tr key={s.id}>
                      <td className="title-cell">
                        <strong>{s.title}</strong>
                        <span className="muted small" style={{ display: "block" }}>
                          {s.filename} · {(s.size_bytes / 1024).toFixed(0)} KB · {s.section_count} sections
                        </span>
                        {r && (
                          <span className="small" style={{ display: "block", marginTop: 4 }}>
                            {r.error ? <span style={{ color: "var(--red)" }}>{r.error}</span> : r.drafts.map((d) => (
                              <Link key={d.id} to={`/knowledge/${d.id}`} style={{ marginRight: 8 }}>{d.title}</Link>
                            ))}
                          </span>
                        )}
                      </td>
                      <td className="num">
                        r{s.revision} {s.status !== "active" && <Pill>Replaced</Pill>}
                      </td>
                      <td className="small">
                        {formatDate(s.uploaded_at, false)}
                        <span className="muted" style={{ display: "block" }}>{s.uploaded_by}</span>
                      </td>
                      <td className="small">
                        {s.rights_cleared ? <Pill tone="green">Cleared</Pill> : <Pill tone="red">Not cleared</Pill>}
                        {s.synthetic && <Pill>Sample</Pill>}
                      </td>
                      <td>
                        <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                          <Button size="sm" variant="ghost" onClick={() => void downloadFile(`/sources/${s.id}/file`, s.filename)}>Original</Button>
                          {can("draft.edit") && s.status === "active" && (
                            <Button size="sm" variant="secondary" busy={busyId === s.id} onClick={() => extract(s)}>
                              Create drafts
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {uploading && <UploadModal onClose={() => setUploading(false)} onDone={() => void sources.reload()} />}
    </div>
  );
}
