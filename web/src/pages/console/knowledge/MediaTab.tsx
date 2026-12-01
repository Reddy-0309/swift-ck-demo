import { useState } from "react";
import { useSession } from "../../../app/session";
import { api, downloadFile } from "../../../lib/api";
import { LANGUAGE_NAMES, isLanguage, type MediaItem, type VersionDetail } from "../../../lib/types";
import { useAction, useQuery } from "../../../lib/useApi";
import { useBlobUrl } from "../../../ui/useBlob";
import { Button, Empty, ErrorNotice, Field, Modal, Notice, Panel, StatusPill, useToast } from "../../../ui/kit";

const KIND: Record<MediaItem["type"], string> = {
  slide: "Slide",
  narration: "Narration",
  source_figure: "Figure from the source",
  annotated_diagram: "Labelled diagram",
};

function Preview({ item }: { item: MediaItem }) {
  const visual = item.type === "source_figure" || item.type === "annotated_diagram";
  const audio = item.type === "narration";
  const { url } = useBlobUrl(visual || audio ? item.file_uri : null);
  if (item.type === "slide") {
    return (
      <Button size="sm" variant="secondary" icon="download" onClick={() => void downloadFile(item.file_uri, `${item.title}.pptx`)}>
        Download slide
      </Button>
    );
  }
  if (visual && url) return <img src={url} alt={item.title} style={{ maxWidth: "100%", borderRadius: 6, border: "1px solid var(--line)" }} />;
  if (audio && url) return <audio controls src={url} style={{ width: "100%" }} />;
  return null;
}

function FileModal({ version, kind, onClose, onSaved }: { version: VersionDetail; kind: "narration" | "figure"; onClose: () => void; onSaved: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [language, setLanguage] = useState("en");
  const [rights, setRights] = useState("");
  const [licence, setLicence] = useState("");
  const action = useAction();
  const toast = useToast();
  const approved = version.variants.filter((v) => v.state === "approved" || v.is_source);
  return (
    <Modal
      open
      title={kind === "narration" ? "Attach a narration recording" : "Import a figure from the source"}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            busy={action.busy}
            disabled={!file || !rights.trim()}
            onClick={() => {
              const form = new FormData();
              form.set("file", file!);
              form.set("rights_id", rights.trim());
              form.set("license_note", licence);
              if (kind === "narration") form.set("language", language);
              void action.run(
                () => api.upload(`/versions/${version.id}/media/${kind}`, form),
                () => {
                  toast("Added. It needs approval before workers see it.");
                  onSaved();
                  onClose();
                },
              );
            }}
          >
            Add
          </Button>
        </>
      }
    >
      <div className="stack">
        <Notice>Only content Swift or the client has the right to use. Record where the rights come from. The file is checked against the approved text before it can be approved.</Notice>
        <Field label={kind === "narration" ? "Audio file (WAV, MP3, M4A)" : "Image file (PNG or JPG)"}>
          <input type="file" accept={kind === "narration" ? "audio/*" : "image/png,image/jpeg"} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
        {kind === "narration" && (
          <Field label="Language of the recording">
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              {approved.map((v) => (
                <option key={v.language} value={v.language}>
                  {isLanguage(v.language) ? LANGUAGE_NAMES[v.language].english : v.language}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Rights reference" hint="A contract, licence or asset number.">
          <input value={rights} onChange={(e) => setRights(e.target.value)} />
        </Field>
        <Field label="Licence note">
          <input value={licence} onChange={(e) => setLicence(e.target.value)} />
        </Field>
        <ErrorNotice error={action.error} />
      </div>
    </Modal>
  );
}

export function MediaTab({ version }: { version: VersionDetail }) {
  const { can } = useSession();
  const media = useQuery(() => api.get<MediaItem[]>(`/versions/${version.id}/media`), [version.id]);
  const action = useAction();
  const toast = useToast();
  const [adding, setAdding] = useState<null | "narration" | "figure">(null);
  const [slideLang, setSlideLang] = useState("en");
  const produce = can("media.produce");
  const approve = can("media.approve");
  const approvedLangs = version.variants.filter((v) => v.state === "approved" || v.is_source);
  const items = media.data ?? [];
  const run = (fn: () => Promise<unknown>, message: string) =>
    void action.run(fn, () => {
      toast(message);
      void media.reload();
    });

  return (
    <div className="stack">
      {version.state !== "published" && <Notice>Media is made from published wording, so each item always matches the approved text.</Notice>}
      <ErrorNotice error={media.error ?? action.error} />
      {produce && version.state === "published" && (
        <Panel title="Add media">
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <select value={slideLang} onChange={(e) => setSlideLang(e.target.value)} aria-label="Slide language">
              {approvedLangs.map((v) => (
                <option key={v.language} value={v.language}>
                  {isLanguage(v.language) ? LANGUAGE_NAMES[v.language].english : v.language}
                </option>
              ))}
            </select>
            <Button size="sm" variant="secondary" busy={action.busy} onClick={() => run(() => api.post(`/versions/${version.id}/media/slide`, { language: slideLang }), "Slide created from the approved text")}>
              Create slide
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setAdding("narration")}>Attach narration</Button>
            <Button size="sm" variant="secondary" onClick={() => setAdding("figure")}>Import figure</Button>
          </div>
        </Panel>
      )}
      <Panel flush>
        {media.loading && !media.data ? (
          <Empty title="Loading…" />
        ) : items.length === 0 ? (
          <Empty title="No media yet">Slides are made from the approved text. Narration and figures carry their rights reference.</Empty>
        ) : (
          <ul className="media-grid" style={{ listStyle: "none", margin: 0, padding: 16 }}>
            {items.map((m) => (
              <li key={m.id} className="media-card">
                <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                  <strong>{KIND[m.type]}</strong>
                  <StatusPill state={m.stale ? "withdrawn" : m.state} />
                  {m.stale && <span className="small muted">{m.stale_reason || "Out of date"}</span>}
                </div>
                <p className="small" style={{ margin: "6px 0" }}>{m.title}</p>
                <Preview item={m} />
                <p className="small muted" style={{ marginTop: 8 }}>
                  Rights: {m.rights_id}
                  {m.license_note ? ` · ${m.license_note}` : ""}
                  {m.approved_by ? ` · Approved by ${m.approved_by}` : ""}
                </p>
                {m.state === "draft" && approve && (
                  <div className="row" style={{ gap: 6, marginTop: 8 }}>
                    <Button size="sm" onClick={() => run(() => api.post(`/media/${m.id}/approve`, { note: "" }), "Media approved")}>Approve</Button>
                    <Button size="sm" variant="ghost" onClick={() => run(() => api.post(`/media/${m.id}/reject`, { note: "Rejected on review" }), "Media rejected")}>Reject</Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {adding && <FileModal version={version} kind={adding} onClose={() => setAdding(null)} onSaved={() => void media.reload()} />}
    </div>
  );
}
