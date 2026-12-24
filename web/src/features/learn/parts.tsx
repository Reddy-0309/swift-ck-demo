import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Circle, CircleDot, Lock } from "lucide-react";
import { useEffect } from "react";
import { Link } from "react-router";
import { useMe } from "@/app/session";
import { Panel } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export type Course = Schemas["LearnerCourse"];
export type CourseDetail = Schemas["LearnerCourseOut"];
export type Step = Schemas["LearnerStep"];
export type Content = Schemas["StepContent"];
export interface StepPath {
  course_id: string;
  step_id: string;
}

/** Every key starts with the person: two people may share one phone. */
export function useLearnKeys() {
  const { me } = useMe();
  return (...parts: string[]) => ["learn", me.id, ...parts];
}

export function useCourse(id: string) {
  const key = useLearnKeys();
  return useQuery({
    queryKey: key("course", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/learn/courses/{course_id}", { params: { path: { course_id: id } }, signal })),
  });
}

/** Load the lists and the course again, because work on one step can open others. */
export function useProgress() {
  const key = useLearnKeys();
  const queries = useQueryClient();
  return () => queries.invalidateQueries({ queryKey: key() });
}

/**
 * A package or a video sends its last report while it closes. Load progress again just after that, so
 * the course does not show what was true before.
 */
export function useProgressOnLeave() {
  const { me } = useMe();
  const queries = useQueryClient();
  useEffect(
    () => () => {
      setTimeout(() => void queries.invalidateQueries({ queryKey: ["learn", me.id] }), 1000);
    },
    [queries, me.id],
  );
}

export function useLearnChange<T>(after?: (result: T) => void) {
  const progress = useProgress();
  return useMutation({
    mutationFn: (change: () => Promise<T>) => change(),
    onSuccess: async (result) => {
      after?.(result);
      await progress();
    },
  });
}

const ICON = { locked: Lock, open: Circle, started: CircleDot, done: Check };

export function StepStatus({ status }: { status: Step["status"] }) {
  const { t } = useI18n();
  const Icon = ICON[status];
  return (
    <span className={`inline-flex items-center gap-1.5 text-sm font-semibold ${status === "done" ? "text-safe" : "text-muted"}`}>
      <Icon aria-hidden className="size-4 shrink-0" />
      {t(`step.${status}`)}
    </span>
  );
}

/** Whole numbers only, and never rounded up to a pass. */
export const percent = (share: number) => Math.floor(share * 100 + 1e-6);

/** From a guide at work back to the courses that teach it. Says nothing when there are none. */
export function CoursesAbout({ guideKey }: { guideKey: string }) {
  const { t } = useI18n();
  const { away } = useMe();
  const key = useLearnKeys();
  const list = useQuery({
    enabled: !away,
    queryKey: key("about", guideKey),
    queryFn: ({ signal }) => unwrap(client.GET("/api/learn/guides/{key}/courses", { params: { path: { key: guideKey } }, signal })),
  });
  if (!list.data?.length) return null;
  return (
    <Panel title={t("learn.courses")}>
      <ul>
        {list.data.map((c) => (
          <li key={c.id}>
            <Link to={`/learn/${c.id}`} className="flex min-h-11 items-center">
              <In language={c.language}>{c.title}</In>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
