import { useState } from "react";
import { api, downloadFile } from "../lib/api";
import { toCsv, type ImportPreview, type ImportResult } from "../lib/lms";
import { useAction } from "../lib/useApi";
import { Button, ErrorNotice, Field, Modal, Notice, Pill } from "./kit";

function saveCsv(name: string, rows: string[][]): void {
  const url = URL.createObjectURL(new Blob([toCsv(rows)], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

const ACTION: Record<ImportPreview["rows"][number]["action"], ["green" | "blue" | "red", string]> = {
  create: ["green", "New"],
  update: ["blue", "Update"],
  error: ["red", "Fix"],
};

/** Add many people from a spreadsheet: check the file first, then create them. */
export function PeopleImport({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const preview = useAction<ImportPreview>();
  const apply = useAction<ImportResult>();
  const [shown, setShown] = useState(false);
  const result = apply.result;
  const plan = preview.result;

  const send = (dry: boolean) => {
    if (!file) return null;
    const form = new FormData();
    form.append("file", file);
    form.append("dry_run", String(dry));
    return api.upload<ImportPreview & Partial<ImportResult>>("/lms/people/import", form);
  };
  const check = () => void preview.run(async () => (await send(true)) as ImportPreview);
  const create = () =>
    void apply.run(async () => (await send(false)) as ImportResult, () => {
      onDone();
    });

  return (
    <Modal
      open
      title="Add people from a file"
      onClose={onClose}
      footer={
        result ? (
          <Button onClick={onClose}>Done</Button>
        ) : (
          <>
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            {!plan ? (
              <Button busy={preview.busy} disabled={!file} onClick={check}>
                Check the file
              </Button>
            ) : (
              <Button busy={apply.busy} disabled={plan.summary.error > 0 || plan.summary.create + plan.summary.update === 0} onClick={create}>
                {plan.summary.create ? `Add ${plan.summary.create} ${plan.summary.create === 1 ? "person" : "people"}` : "Apply updates"}
              </Button>
            )}
          </>
        )
      }
    >
      <div className="stack">
        {!result && (
          <>
            <p className="muted" style={{ margin: 0 }}>
              Upload a CSV with a header row. Columns: <strong>name</strong>, <strong>email</strong>, work_role, groups (separate several with “;”), role, username. People already here, matched by email or username, are updated instead of added twice. Up to 300 people at a time.
            </p>
            <div>
              <Button variant="secondary" size="sm" icon="download" onClick={() => void downloadFile("/lms/people/template.csv", "people-template.csv")}>
                Download a template
              </Button>
            </div>
            <Field label="CSV file">
              <input
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => {
                  setFile(e.target.files?.[0] ?? null);
                  preview.reset();
                  setShown(false);
                }}
              />
            </Field>
            <ErrorNotice error={preview.error ?? apply.error} />
          </>
        )}

        {plan && !result && (
          <>
            <p style={{ margin: 0 }}>
              <strong>{plan.summary.create}</strong> new · <strong>{plan.summary.update}</strong> to update · <strong>{plan.summary.error}</strong> with problems
            </p>
            {plan.summary.error > 0 && <Notice tone="warn">Fix the rows marked “Fix” in your file and check it again. Nothing has been added yet.</Notice>}
            <div className="table-wrap" style={{ maxHeight: 280, overflow: "auto" }}>
              <table className="table lx-import-table">
                <thead>
                  <tr>
                    <th>Row</th>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Job</th>
                    <th>Groups</th>
                    <th><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {(shown ? plan.rows : plan.rows.slice(0, 40)).map((r) => {
                    const [tone, label] = ACTION[r.action];
                    return (
                      <tr key={r.row}>
                        <td className="num">{r.row}</td>
                        <td>{r.name || "—"}</td>
                        <td>{r.email || "—"}</td>
                        <td>{r.work_role ? r.work_role.replace(/_/g, " ") : "—"}</td>
                        <td>{r.groups.join(", ") || "—"}</td>
                        <td className={r.problems.length ? "problem" : undefined}>
                          <Pill tone={tone}>{label}</Pill>
                          {r.problems.length > 0 && <span style={{ display: "block" }}>{r.problems.join("; ")}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {!shown && plan.rows.length > 40 && (
              <Button variant="ghost" size="sm" onClick={() => setShown(true)}>
                Show all {plan.rows.length} rows
              </Button>
            )}
          </>
        )}

        {result && (
          <>
            <Notice tone="ok">
              {result.created.length} added, {result.updated} updated.
            </Notice>
            {result.created.length > 0 && (
              <>
                <p style={{ margin: 0 }}>
                  Each new person has a temporary password. <strong>This is the only time they are shown</strong>, so download the list now and share each one securely.
                </p>
                <div>
                  <Button icon="download" onClick={() => saveCsv("new-people-passwords.csv", [["Name", "Username", "Temporary password"], ...result.created.map((c) => [c.name, c.username, c.password])])}>
                    Download the list
                  </Button>
                </div>
              </>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
