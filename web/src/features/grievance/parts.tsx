import type { SubmitEvent } from "react";
import { Button, ErrorNotice, Notice, SelectField, Tag, TextArea } from "@/design/ui";
import type { Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

export const TOPICS = ["wrong_guidance", "privacy", "access", "conduct", "other"] as const;
export type Topic = (typeof TOPICS)[number];
export const topicOf = (value: string | undefined): Topic => TOPICS.find((x) => x === value) ?? "other";

export function TopicAndText() {
  const { t } = useI18n();
  return (
    <>
      <SelectField name="topic" label={t("complaint.topic")}>
        {TOPICS.map((x) => (
          <option key={x} value={x}>
            {t(`complaint.topic.${x}`)}
          </option>
        ))}
      </SelectField>
      <TextArea name="text" label={t("complaint.text")} rows={4} minLength={2} maxLength={5000} required />
    </>
  );
}

/** Shown once, straight after sending. */
export function Receipt({ filed }: { filed: Schemas["ComplaintFiled"] }) {
  const { t, language } = useI18n();
  return (
    <div className="grid gap-3" role="status">
      <p className="font-semibold">{t("complaint.received")}</p>
      <p>{t("complaint.keep")}</p>
      <p className="rounded-md border border-line bg-paper p-4 text-center text-xl font-bold tabular-nums">
        <bdi>{filed.code}</bdi>
      </p>
      <p>{t("complaint.answerBy", { when: dateTime(filed.acknowledge_by, language) })}</p>
      <p>{t("complaint.decideBy", { when: dateTime(filed.resolve_by, language) })}</p>
    </div>
  );
}

export function Complaint({
  complaint: c,
  busy,
  error,
  onReply,
}: {
  complaint: Schemas["ComplaintOut"];
  busy: boolean;
  error: unknown;
  onReply: (text: string) => void;
}) {
  const { t, language } = useI18n();
  const reply = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    onReply(formValues(e.currentTarget).text ?? "");
  };
  return (
    <div className="grid gap-3">
      <p className="flex flex-wrap items-center gap-2">
        <strong>{named(t, "complaint.topic", c.topic)}</strong>
        <Tag>{named(t, "complaint.state", c.state)}</Tag>
        {c.outcome && <Tag>{named(t, "complaint.outcome", c.outcome)}</Tag>}
      </p>
      <p className="text-sm text-muted">
        {t("complaint.sent", { when: dateTime(c.received_at, language) })}
        {!c.acknowledged_at && <span className="block">{t("complaint.answerBy", { when: dateTime(c.acknowledge_by, language) })}</span>}
        {!c.resolved_at && <span className="block">{t("complaint.decideBy", { when: dateTime(c.resolve_by, language) })}</span>}
        {c.officer && <span className="block">{t("complaint.officer", { name: c.officer })}</span>}
      </p>
      {c.late && !c.resolved_at && <Notice>{t("complaint.late")}</Notice>}
      <ul className="grid gap-3">
        <li className="border-s-4 border-line ps-3">
          <p className="text-sm font-semibold">{t("complaint.you")}</p>
          <p dir="auto" className="whitespace-pre-line">{c.text}</p>
        </li>
        {c.entries.map((e, n) => (
          <li key={n} className={`border-s-4 ps-3 ${e.kind === "answer" ? "border-accent" : "border-line"}`}>
            <p className="text-sm">
              <strong>{e.kind === "answer" ? <bdi>{e.by_name}</bdi> : t("complaint.you")}</strong>{" "}
              <span className="text-muted">{dateTime(e.at, language)}</span>
            </p>
            <p dir="auto" className="whitespace-pre-line">{e.text}</p>
          </li>
        ))}
      </ul>
      {c.state !== "resolved" && (
        // A new form after each message, so the field is empty again.
        <form key={c.entries.length} className="grid gap-3" onSubmit={reply}>
          <ErrorNotice error={error} />
          <TextArea name="text" label={t("complaint.reply")} minLength={2} maxLength={5000} required />
          <div>
            <Button type="submit" busy={busy}>
              {t("complaint.replySend")}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
