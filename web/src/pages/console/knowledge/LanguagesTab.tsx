import { useState } from "react";
import { useSession } from "../../../app/session";
import { api } from "../../../lib/api";
import { LANGUAGES, LANGUAGE_NAMES, isLanguage, type Variant, type VersionDetail } from "../../../lib/types";
import { useAction } from "../../../lib/useApi";
import { Procedure } from "../../../ui/Procedure";
import { Button, ErrorNotice, Field, Modal, Notice, Panel, Pill, StatusPill, formatDate, personName, useToast } from "../../../ui/kit";

function Editor({ version, language, existing, onClose, onSaved }: { version: VersionDetail; language: string; existing?: Variant; onClose: () => void; onSaved: () => void }) {
  const source = version.variants.find((v) => v.is_source)!;
  const ordered = [...source.blocks].sort((a, b) => a.order - b.order);
  const [title, setTitle] = useState(existing?.title ?? "");
  const [texts, setTexts] = useState<Record<string, string>>(Object.fromEntries((existing?.blocks ?? []).map((b) => [b.id, b.text])));
  const action = useAction();
  const toast = useToast();
  const name = isLanguage(language) ? LANGUAGE_NAMES[language] : { english: language, native: language };
  return (
    <Modal
      open
      wide
      title={`${existing ? "Edit" : "Write"} ${name.english} version`}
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
                () => api.put(`/versions/${version.id}/translations/${language}`, { title, blocks: ordered.map((b) => ({ id: b.id, text: texts[b.id] ?? "" })) }),
                () => {
                  toast("Translation saved as a draft");
                  onSaved();
                  onClose();
                },
              )
            }
          >
            Save draft
          </Button>
        </>
      }
    >
      <div className="stack">
        <Notice>A different person approves this version, and a safety-critical one also needs an independent hazard check. Keep codes, numbers and units exactly as they are in English.</Notice>
        <ErrorNotice error={action.error} />
        <Field label={`Title in ${name.english}`}>
          <input lang={language} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        {ordered.map((b) => (
          <div key={b.id} className="translate">
            <p className="small muted" lang="en">
              {b.text}
            </p>
            <textarea lang={language} rows={2} value={texts[b.id] ?? ""} onChange={(e) => setTexts((t) => ({ ...t, [b.id]: e.target.value }))} aria-label={`${name.english} text for: ${b.text.slice(0, 40)}`} />
          </div>
        ))}
      </div>
    </Modal>
  );
}

export function LanguagesTab({ version, onChanged }: { version: VersionDetail; onChanged: () => void }) {
  const { can, currentOrg } = useSession();
  const toast = useToast();
  const action = useAction();
  const [editing, setEditing] = useState<string | null>(null);
  const [viewing, setViewing] = useState<string | null>(null);
  const [withdrawing, setWithdrawing] = useState<Variant | null>(null);
  const [reason, setReason] = useState("");
  const published = version.state === "published";
  const wanted = (currentOrg?.languages ?? [...LANGUAGES]).filter(isLanguage);
  const byLang = new Map(version.variants.map((v) => [v.language, v]));
  const source = version.variants.find((v) => v.is_source);
  const shown = byLang.get(viewing ?? "");

  const step = (fn: () => Promise<unknown>, message: string) =>
    void action.run(fn, () => {
      toast(message);
      onChanged();
    });

  return (
    <div className="stack">
      {!published && <Notice>Translations start once the English version is published, so every language is drafted from the approved wording.</Notice>}
      <ErrorNotice error={action.error} />
      <Panel flush>
        <div className="table-wrap" tabIndex={0}>
          <table className="table">
            <thead>
              <tr>
                <th>Language</th>
                <th>Status</th>
                <th>Translated by</th>
                <th>Reviewed by</th>
                <th>Safety check</th>
                <th><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {wanted.map((l) => {
                const v = byLang.get(l);
                const isSource = v?.is_source;
                return (
                  <tr key={l}>
                    <td className="title-cell">
                      <strong lang={l}>{LANGUAGE_NAMES[l].native}</strong>
                      <span className="muted small" style={{ display: "block" }}>
                        {LANGUAGE_NAMES[l].english}
                      </span>
                    </td>
                    <td>{v ? isSource ? <Pill tone="blue">Source</Pill> : <StatusPill state={v.state} /> : <span className="muted small">Not started</span>}</td>
                    <td className="small">{v && !isSource ? personName(v.drafted_by) : "—"}</td>
                    <td className="small">{v && !isSource ? (v.reviewer ? personName(v.reviewer) : <span className="muted">Waiting</span>) : "—"}</td>
                    <td className="small">
                      {v && !isSource ? (v.hazard_check_required ? (v.hazard_checker ? personName(v.hazard_checker) : <span className="muted">Waiting</span>) : <span className="muted">Not required</span>) : "—"}
                    </td>
                    <td>
                      <div className="row" style={{ gap: 6, justifyContent: "flex-end", flexWrap: "wrap" }}>
                        {v && <Button size="sm" variant="ghost" onClick={() => setViewing(viewing === l ? null : l)}>{viewing === l ? "Hide" : "View"}</Button>}
                        {published && !isSource && can("language.draft") && (!v || v.state === "draft") && (
                          <Button size="sm" variant="secondary" onClick={() => setEditing(l)}>{v ? "Edit" : "Write"}</Button>
                        )}
                        {v && !isSource && v.state === "draft" && can("language.approve") && !v.reviewer && (
                          <Button size="sm" onClick={() => step(() => api.post(`/variants/${v.id}/approve`, { note: "Reviewed for meaning and wording" }), "Language review recorded")}>
                            Approve wording
                          </Button>
                        )}
                        {v && !isSource && v.state === "draft" && v.hazard_check_required && !v.hazard_checker && can("hazard.check") && (
                          <Button size="sm" onClick={() => step(() => api.post(`/variants/${v.id}/hazard-check`, { note: "Warnings, prohibitions and escalation checked against the English" }), "Safety check recorded")}>
                            Safety check
                          </Button>
                        )}
                        {v && !isSource && v.state === "approved" && can("version.review") && (
                          <Button size="sm" variant="ghost" onClick={() => { setWithdrawing(v); setReason(""); }}>Withdraw</Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>
      <p className="small muted">Demonstration translations were drafted to show the workflow. A qualified native-speaker domain reviewer must check each one before real use.</p>
      {shown && source && (
        <Panel title={`${LANGUAGE_NAMES[viewing as keyof typeof LANGUAGE_NAMES]?.english ?? viewing} version`}>
          <h3 lang={viewing ?? undefined} style={{ marginBottom: 8 }}>{shown.title}</h3>
          <Procedure blocks={shown.blocks} lang={shown.language} />
          {shown.approved_at && <p className="small muted" style={{ marginTop: 12 }}>Approved {formatDate(shown.approved_at, false)}</p>}
        </Panel>
      )}
      {editing && <Editor version={version} language={editing} existing={byLang.get(editing)} onClose={() => setEditing(null)} onSaved={onChanged} />}
      {withdrawing && (
        <Modal
          open
          title={`Withdraw ${LANGUAGE_NAMES[withdrawing.language as keyof typeof LANGUAGE_NAMES]?.english ?? withdrawing.language} version`}
          onClose={() => setWithdrawing(null)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setWithdrawing(null)}>Cancel</Button>
              <Button variant="danger" disabled={!reason.trim()} busy={action.busy} onClick={() => step(() => api.post(`/variants/${withdrawing.id}/withdraw`, { reason: reason.trim() }).then(() => setWithdrawing(null)), "Language version withdrawn")}>
                Withdraw
              </Button>
            </>
          }
        >
          <Field label="Reason">
            <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        </Modal>
      )}
    </div>
  );
}
