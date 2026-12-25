import { useQuery } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";

export type Project = Schemas["ProjectOut"];
export type Deliverable = Schemas["DeliverableOut"];
export type Stage = Schemas["StageOut"];
export type Task = Schemas["StudioTaskOut"];
export type Change = Schemas["ChangeOut"];
export type StaffBuild = Schemas["StaffBuild"];
export type ClientBuild = Schemas["ClientBuild"];
export type Pin = Schemas["StaffPinOut"] | Schemas["PinOut"];

export function useProjects() {
  const key = useKeys();
  return useQuery({ queryKey: key("projects"), queryFn: ({ signal }) => unwrap(client.GET("/api/projects", { signal })) });
}

export function useOpenTasks() {
  const key = useKeys();
  return useQuery({ queryKey: key("projects", "tasks"), queryFn: ({ signal }) => unwrap(client.GET("/api/project-tasks", { signal })) });
}

export function useProject(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("projects", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/projects/{project_id}", { params: { path: { project_id: id } }, signal })),
  });
}

export function useBriefs(enabled: boolean) {
  const key = useKeys();
  return useQuery({ enabled, queryKey: key("briefs"), queryFn: ({ signal }) => unwrap(client.GET("/api/briefs", { signal })) });
}

export function useFormats() {
  const key = useKeys();
  return useQuery({ queryKey: key("formats"), staleTime: Infinity, queryFn: ({ signal }) => unwrap(client.GET("/api/project-formats", { signal })) });
}

export function useBuilds(deliverableId: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("builds", deliverableId),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/deliverables/{deliverable_id}/builds", { params: { path: { deliverable_id: deliverableId } }, signal })),
    refetchInterval: (q) => (q.state.data?.some((b) => b.status === "processing") ? 2000 : false),
  });
}

export const KINDS = ["course", "guide", "video", "document", "application"] as const;
export const DAYS = [1, 2, 3, 4, 5, 6, 7] as const;

/** "2030-01-26, 2030-08-15", however it was separated. */
export const daysOf = (text: string) => text.split(/[\s,;]+/).filter(Boolean);
