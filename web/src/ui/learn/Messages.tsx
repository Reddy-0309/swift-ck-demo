import { useState } from "react";
import { api } from "../../lib/api";
import { WEEKDAYS, type MailRow, type OrgSettings, type Reminders } from "../../lib/lms";
import { useAction, useQuery } from "../../lib/useApi";
import { Button, Empty, ErrorNotice, Field, Notice, Panel, Pill, formatDate, useToast } from "../kit";

const KIND: Record<string, string> = {
  due_soon: "Due soon",
  overdue: "Overdue",
  expiry: "Certificate expiring",
  digest: "Weekly summary",
  nudge: "Reminder from a manager",
};
const STATUS: Record<MailRow["status"], ["gray" | "green" | "red" | "blue", string]> = {
  queued: ["gray", "Waiting"],
  recorded: ["blue", "Recorded"],
  sent: ["green", "Sent"],
  failed: ["red", "Failed"],
};

function Rules({ value, onSaved }: { value: Reminders; onSaved: (r: Reminders) => void }) {
  const [r, setR] = useState<Reminders>(value);
  const save = useAction<Reminders>();
  const toast = useToast();
  const num = (k: keyof Reminders) => (e: { target: { value: string } }) => setR({ ...r, [k]: Number(e.target.value) });
  return (
    <Panel title="When reminders go out">
      <div className="stack">
        <label className="check">
          <input type="checkbox" checked={r.enabled} onChange={(e) => setR({ ...r, enabled: e.target.checked })} />
          Send reminders by email
        </label>
        <div className="grid-2">
          <Field label="Course due soon: remind this many days before">
            <input type="number" min={1} max={30} value={r.due_soon_days} onChange={num("due_soon_days")} disabled={!r.enabled} />
          </Field>
          <Field label="Overdue: remind again every (days)">
            <input type="number" min={1} max={30} value={r.overdue_every_days} onChange={num("overdue_every_days")} disabled={!r.enabled} />
          </Field>
          <Field label="Certificate expiring: start this many days before" hint="The course is set again for the learner so they can renew.">
            <input type="number" min={7} max={120} value={r.expiry_days} onChange={num("expiry_days")} disabled={!r.enabled} />
          </Field>
        </div>
        <label className="check">
          <input type="checkbox" checked={r.digest} onChange={(e) => setR({ ...r, digest: e.target.checked })} disabled={!r.enabled} />
          Send managers a weekly summary
        </label>
        {r.digest && r.enabled && (
          <Field label="Summary goes out on">
            <select value={r.digest_weekday} onChange={num("digest_weekday")}>
              {WEEKDAYS.map((d, i) => (
                <option key={d} value={i}>
                  {d}
                </option>
              ))}
            </select>
          </Field>
        )}
        <ErrorNotice error={save.error} />
        <div>
          <Button
            busy={save.busy}
            onClick={() =>
              void save.run(
                () => api.put<Reminders>("/lms/settings/reminders", r),
                (x) => {
                  onSaved(x);
                  toast("Saved");
                },
              )
            }
          >
            Save reminder settings
          </Button>
        </div>
      </div>
    </Panel>
  );
}

/** Reminder rules and a record of the emails the system has sent for this organisation. */
export function MessagesTab() {
  const settings = useQuery(() => api.get<OrgSettings>("/lms/settings"), []);
  const inbox = useQuery(() => api.get<{ messages: MailRow[] }>("/lms/notifications"), []);
  const run = useAction<Record<string, number>>();
  const retry = useAction<{ retried: number; sent: number }>();
  const toast = useToast();
  const [open, setOpen] = useState<string | null>(null);
  const rows = inbox.data?.messages ?? [];
  const real = settings.data?.mail.sends_real_email ?? false;
  const failed = rows.filter((m) => m.status === "failed").length;

  const send = (digest: boolean) =>
    void run.run(
      () => api.post<Record<string, number>>("/lms/notifications/run", { digest }),
      (c) => {
        const n = (c.due_soon ?? 0) + (c.overdue ?? 0) + (c.expiring ?? 0) + (c.digest ?? 0);
        toast(n === 0 ? "Nothing is due for a reminder right now" : `${n} ${n === 1 ? "message" : "messages"} ${real ? "sent" : "recorded"}`);
        void inbox.reload();
      },
    );

  return (
    <div className="stack" style={{ gap: 16 }}>
      <ErrorNotice error={settings.error ?? inbox.error ?? run.error ?? retry.error} />
      {settings.data && !real && (
        <Notice>
          Email is not connected for this environment, so reminders are recorded below instead of being sent. Connect an email server in the API settings to deliver them.
        </Notice>
      )}
      {settings.data && <Rules value={settings.data.reminders} onSaved={(r) => settings.setData({ ...settings.data!, reminders: r })} />}
      <Panel
        title="Messages"
        actions={
          <span className="row wrap" style={{ gap: 6 }}>
            {failed > 0 && (
              <Button variant="secondary" size="sm" busy={retry.busy} onClick={() => void retry.run(() => api.post<{ retried: number; sent: number }>("/lms/notifications/retry"), (r) => { toast(`${r.sent} of ${r.retried} sent`); void inbox.reload(); })}>
                Retry {failed} failed
              </Button>
            )}
            <Button variant="secondary" size="sm" busy={run.busy} onClick={() => send(false)}>
              Send reminders now
            </Button>
            <Button variant="secondary" size="sm" busy={run.busy} onClick={() => send(true)}>
              Send weekly summary now
            </Button>
          </span>
        }
      >
        {inbox.data && rows.length === 0 ? (
          <Empty title="No messages yet">Reminders appear here when someone is due soon, overdue or about to lose a certificate.</Empty>
        ) : (
          <ul className="plain-list">
            {rows.map((m) => {
              const [tone, label] = STATUS[m.status];
              return (
                <li key={m.id} className="lx-mail">
                  <div className="row wrap" style={{ justifyContent: "space-between", gap: 8 }}>
                    <button type="button" className="link-btn" aria-expanded={open === m.id} onClick={() => setOpen(open === m.id ? null : m.id)}>
                      {m.subject}
                    </button>
                    <span className="row" style={{ gap: 6 }}>
                      <Pill>{KIND[m.kind] ?? m.kind}</Pill>
                      <Pill tone={tone}>{label}</Pill>
                    </span>
                  </div>
                  <span className="muted small">
                    To {m.to} · {formatDate(m.created_at)}
                  </span>
                  {m.error && <p className="small" style={{ color: "var(--red)", margin: "4px 0 0" }}>{m.error}</p>}
                  {open === m.id && <pre>{m.body}</pre>}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </div>
  );
}
