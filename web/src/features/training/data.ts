import { useQuery } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";

export function useSessions(past: boolean) {
  const key = useKeys();
  return useQuery({
    queryKey: key("sessions", past),
    queryFn: ({ signal }) => unwrap(client.GET("/api/sessions", { params: { query: { past } }, signal })),
  });
}

/** People check in while this is open, so it looks again by itself. */
export function useSessionDetail(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("session", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/sessions/{session_id}", { params: { path: { session_id: id } }, signal })),
    refetchInterval: 10_000,
  });
}

export function useChoices(enabled: boolean) {
  const key = useKeys();
  return useQuery({ enabled, queryKey: key("session-choices"), queryFn: ({ signal }) => unwrap(client.GET("/api/session-choices", { signal })) });
}
