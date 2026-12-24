import { useQuery } from "@tanstack/react-query";
import { Tag } from "@/design/ui";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export type Report = Schemas["CourseReport"];

export function useOverview(quarter: string | null) {
  const key = useKeys();
  return useQuery({
    queryKey: key("impact", quarter),
    queryFn: ({ signal }) => unwrap(client.GET("/api/impact", { params: { query: quarter ? { quarter } : {} }, signal })),
  });
}

export function useReport(id: string, quarter: string | null) {
  const key = useKeys();
  return useQuery({
    queryKey: key("impact", id, quarter),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/impact/courses/{course_id}", { params: { path: { course_id: id }, query: quarter ? { quarter } : {} }, signal })),
  });
}

export function useKpis() {
  const key = useKeys();
  return useQuery({ queryKey: key("kpis"), queryFn: ({ signal }) => unwrap(client.GET("/api/kpis", { signal })) });
}

export function useChecklists() {
  const key = useKeys();
  return useQuery({ queryKey: key("checklists"), queryFn: ({ signal }) => unwrap(client.GET("/api/checklists", { signal })) });
}

/** A number, or the word that says why there is none. */
export function Figure({ value, suffix = "", sign = false }: { value: number | null; suffix?: string; sign?: boolean }) {
  const { t } = useI18n();
  if (value === null) return <Tag>{t("impact.hidden")}</Tag>;
  return (
    <bdi className="tabular-nums">
      {sign && value > 0 ? "+" : ""}
      {value}
      {suffix}
    </bdi>
  );
}

/** "2026-Q4" as people say it. */
export function quarterName(value: string, t: ReturnType<typeof useI18n>["t"]): string {
  return t("impact.quarterName", { n: value.slice(-1), year: value.slice(0, 4) });
}
