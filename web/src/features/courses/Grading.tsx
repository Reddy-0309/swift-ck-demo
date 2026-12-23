import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Check, ErrorNotice, Loading, Notice, Page, Panel, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

function Work({ work }: { work: Schemas["SubmissionOut"] }) {
  const { t, language } = useI18n();
  const save = useChange<unknown>();
  const [marks, setMarks] = useState(work.rubric.map((r) => (r.given === null ? "" : String(r.given))));
  const most = work.rubric.reduce((sum, r) => sum + r.points, 0);
  const complete = marks.every((m) => m !== "");
  const total = marks.reduce((sum, m) => sum + Number(m), 0);
  const passed = total * 100 >= work.pass_percent * most;
  const graded = work.state !== "submitted";
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = { marks: marks.map(Number), feedback: formValues(e.currentTarget)["feedback"] ?? "", row_version: work.row_version };
    if (!save.isPending) save.mutate(() => unwrap(client.POST("/api/submissions/{submission_id}/grade", { params: { path: { submission_id: work.id } }, body })));
  };
  return (
    <Panel title={`${work.learner}: ${work.step}`}>
      <p className="text-muted">
        {work.course}, {dateTime(work.submitted_at, language)}
      </p>
      {work.text && <p className="max-w-prose whitespace-pre-line">{work.text}</p>}
      {work.file && (
        <p>
          <a href={work.file} className="btn" download>
            {t("grading.file", { name: work.filename ?? "" })}
          </a>
        </p>
      )}
      {graded ? (
        <>
          <Tag kind={work.state === "passed" ? "good" : "strong"}>{t(work.state === "passed" ? "grading.passed" : "grading.returned")}</Tag>
          <ul>
            {work.rubric.map((r, i) => (
              <li key={i}>
                {r.title}: {t("work.given", { given: r.given ?? 0, points: r.points })}
              </li>
            ))}
          </ul>
          <p className="whitespace-pre-line">{work.feedback}</p>
        </>
      ) : (
        <form className="grid gap-4" onSubmit={submit}>
          <ErrorNotice error={save.error} />
          {work.rubric.map((r, i) => (
            <div key={i} className="max-w-md">
              <TextField
                type="number"
                required
                min={0}
                max={r.points}
                label={r.title}
                hint={t("work.max", { points: r.points })}
                value={marks[i]}
                onChange={(e) => setMarks(marks.map((m, j) => (i === j ? e.target.value : m)))}
              />
            </div>
          ))}
          <TextArea name="feedback" maxLength={4000} rows={3} label={t("grading.feedback")} />
          {complete && <Notice>{t(passed ? "grading.willPass" : "grading.willReturn", { total, most, percent: work.pass_percent })}</Notice>}
          <div>
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("grading.send")}
            </Button>
          </div>
        </form>
      )}
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const key = useKeys();
  const [graded, setGraded] = useState(false);
  const list = useQuery({
    queryKey: key("submissions", graded),
    queryFn: ({ signal }) => unwrap(client.GET("/api/submissions", { params: { query: { graded } }, signal })),
  });
  return (
    <Page title={t("nav.grading")}>
      <Check label={t("grading.showGraded")} checked={graded} onChange={(e) => setGraded(e.target.checked)} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && (
        <Panel>
          <p>{t(graded ? "grading.noneGraded" : "grading.none")}</p>
        </Panel>
      )}
      {list.data?.map((w) => (
        <Work key={w.id} work={w} />
      ))}
    </Page>
  );
}
