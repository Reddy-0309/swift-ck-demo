import { useQuery } from "@tanstack/react-query";
import { Button, ErrorNotice, Notice, Panel, TextArea } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { client, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { useLearnChange, useLearnKeys, type CourseDetail } from "./parts";

const STARS = [1, 2, 3, 4, 5];

/** Appears after the course is finished. The service keeps no name with an answer. */
export function Survey({ course }: { course: CourseDetail }) {
  const { t } = useI18n();
  const key = useLearnKeys();
  const params = { path: { course_id: course.id } };
  const query = useQuery({ queryKey: key("survey", course.id), queryFn: ({ signal }) => unwrap(client.GET("/api/learn/courses/{course_id}/survey", { params, signal })) });
  const send = useLearnChange<unknown>();
  if (query.error) return <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />;
  if (query.data?.state === "answered" && send.isSuccess) return <Notice kind="done">{t("survey.thanks")}</Notice>;
  if (query.data?.state !== "open") return null;
  const questions = query.data.questions;
  return (
    <Panel title={t("survey.yours")}>
      <p className="max-w-prose">{t("survey.promise")}</p>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          const form = formValues(e.currentTarget);
          const given = questions.map((q) => [q, (form[q.key] ?? "").trim()] as const).filter(([, v]) => v);
          send.mutate(() =>
            unwrap(
              client.POST("/api/learn/courses/{course_id}/survey", {
                params,
                body: {
                  ratings: Object.fromEntries(given.filter(([q]) => q.kind === "rating").map(([q, v]) => [q.key, Number(v)])),
                  texts: Object.fromEntries(given.filter(([q]) => q.kind === "text").map(([q, v]) => [q.key, v])),
                },
              }),
            ),
          );
        }}
      >
        <ErrorNotice error={send.error} />
        {questions.map((q) =>
          q.kind === "rating" ? (
            <fieldset key={q.key} className="grid gap-2">
              <legend className="font-semibold">
                <In language={course.language}>{q.text}</In>
              </legend>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="text-sm text-muted">{t("survey.low")}</span>
                {STARS.map((n) => (
                  <label key={n} className="flex min-h-11 min-w-11 items-center gap-2">
                    <input type="radio" name={q.key} value={n} className="size-5 accent-brand" />
                    <bdi>{n}</bdi>
                  </label>
                ))}
                <span className="text-sm text-muted">{t("survey.high")}</span>
              </div>
            </fieldset>
          ) : (
            <TextArea key={q.key} name={q.key} label={q.text} rows={3} maxLength={1000} />
          ),
        )}
        <div>
          <Button type="submit" kind="primary" busy={send.isPending}>
            {t("survey.send")}
          </Button>
        </div>
      </form>
    </Panel>
  );
}
