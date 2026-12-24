import { useQuery } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";

// The keys are the ones of the client in view, so `useChange` also loads these lists again.
export type Question = Schemas["QuestionIn"];

export function useCourses() {
  const key = useKeys();
  return useQuery({ queryKey: key("courses"), queryFn: ({ signal }) => unwrap(client.GET("/api/courses", { signal })) });
}

export function useStaffCourse(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("courses", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/courses/{course_id}", { params: { path: { course_id: id } }, signal })),
  });
}

export function useBanks() {
  const key = useKeys();
  return useQuery({ queryKey: key("banks"), queryFn: ({ signal }) => unwrap(client.GET("/api/question-banks", { signal })) });
}

const working = (rows: { status: string }[] | undefined) =>
  rows?.some((r) => r.status !== "ready" && r.status !== "failed") ? 2000 : false;

export function useCourseware() {
  const key = useKeys();
  return useQuery({
    queryKey: key("courseware"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/courseware", { signal })),
    refetchInterval: (q) => working(q.state.data),
  });
}

export function useVideos() {
  const key = useKeys();
  return useQuery({
    queryKey: key("videos"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/videos", { signal })),
    refetchInterval: (q) => working(q.state.data),
  });
}

export function useCourseGuides() {
  const key = useKeys();
  return useQuery({ queryKey: key("course-guides"), queryFn: ({ signal }) => unwrap(client.GET("/api/course-guides", { signal })) });
}

export function useGroups() {
  const key = useKeys();
  return useQuery({ queryKey: key("groups"), queryFn: ({ signal }) => unwrap(client.GET("/api/groups", { signal })) });
}

export function usePaths() {
  const key = useKeys();
  return useQuery({ queryKey: key("paths"), queryFn: ({ signal }) => unwrap(client.GET("/api/paths", { signal })) });
}

export function useDirectory() {
  const key = useKeys();
  return useQuery({ queryKey: key("directory"), queryFn: ({ signal }) => unwrap(client.GET("/api/directory", { signal })) });
}
