import type { SyntheticEvent } from "react";
import { Button, ErrorNotice, Notice, Panel, Tag, TextArea, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { useLearnChange, type Content, type StepPath } from "./parts";

function Rubric({ rows, language }: { rows: Schemas["CriterionOut"][]; language: string }) {
  const { t } = useI18n();
  return (
    <div>
      <h2>{t("work.how")}</h2>
      <ul className="mt-2 divide-y divide-line">
        {rows.map((r, i) => (
          <li key={i} className="flex flex-wrap justify-between gap-x-6 py-2">
            <span lang={language} dir={direction(language)}>
              {r.title}
            </span>
            <span className="tabular-nums">
              {r.given === null ? t("work.max", { points: r.points }) : t("work.given", { given: r.given, points: r.points })}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Assignment({ content, language, path }: { content: Content; language: string; path: StepPath }) {
  const { t, language: mine } = useI18n();
  const send = useLearnChange<unknown>();
  const { work } = content;
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const text = formValues(e.currentTarget)["text"] ?? "";
    const chosen = new FormData(e.currentTarget).get("file");
    const file = chosen instanceof File && chosen.size > 0 ? chosen : null;
    if (send.isPending) return;
    send.mutate(async () => {
      const upload_id = file ? await upload("work", file) : null;
      return unwrap(client.POST("/api/learn/courses/{course_id}/steps/{step_id}/work", { params: { path }, body: { text, upload_id } }));
    });
  };
  return (
    <Panel>
      <p lang={language} dir={direction(language)} className="max-w-prose whitespace-pre-line">
        {content.instructions}
      </p>
      <Rubric rows={work?.rubric.some((r) => r.given !== null) ? work.rubric : (content.rubric ?? [])} language={language} />
      {work && (
        <section aria-label={t("work.yours")} className="grid gap-2 border-t border-line pt-4">
          <p className="flex flex-wrap items-center gap-3">
            <Tag kind={work.state === "passed" ? "good" : "strong"}>{t(work.state === "passed" ? "work.passed" : work.state === "returned" ? "work.returned" : "work.waiting")}</Tag>
            <span className="text-sm text-muted">{dateTime(work.submitted_at, mine)}</span>
          </p>
          <p className="whitespace-pre-line">{work.text}</p>
          {work.filename && (
            <p>
              <bdi>{work.filename}</bdi>
            </p>
          )}
          {work.feedback && (
            <div className="border-s-4 border-control ps-3">
              <p className="font-semibold">{t("work.feedback")}</p>
              <p className="whitespace-pre-line">{work.feedback}</p>
            </div>
          )}
        </section>
      )}
      {(!work || work.state === "returned") && (
        <form className="grid gap-4" onSubmit={submit}>
          <ErrorNotice error={send.error} />
          <TextArea name="text" label={t("work.text")} maxLength={20000} rows={5} />
          <TextField name="file" type="file" label={t("work.file")} />
          {send.isPending && <Notice>{t("app.loading")}</Notice>}
          <div>
            <Button type="submit" kind="primary" busy={send.isPending}>
              {t("work.send")}
            </Button>
          </div>
        </form>
      )}
    </Panel>
  );
}
