import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMe } from "@/app/session";
import { client, unwrap } from "@/lib/api";
import type { Translation, Version } from "@/lib/content";

/** Every key starts with the client, so nothing of one client can appear in another. */
export function useKeys() {
  const { org } = useMe();
  return (...parts: unknown[]) => ["knowledge", org.id, ...parts];
}

export function useVersion(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("version", id),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/versions/{version_id}", { params: { path: { version_id: id } }, signal })),
  });
}

export function useGuide(id: string | undefined) {
  const key = useKeys();
  return useQuery({
    enabled: id !== undefined,
    queryKey: key("guide", id),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/guides/{guide_id}", { params: { path: { guide_id: id ?? "" } }, signal })),
  });
}

/** What a reader gets for one guide. Never from memory: it may have been withdrawn since. */
export function useAnswer(guideKey: string, language: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("answer", guideKey, language),
    staleTime: 0,
    gcTime: 0,
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/knowledge/guides/{key}", { params: { path: { key: guideKey }, query: { language } }, signal })),
  });
}

/** Load everything of this client again. */
export function useRefresh() {
  const key = useKeys();
  const queries = useQueryClient();
  return () => queries.invalidateQueries({ queryKey: key() });
}

export function useGuides() {
  const key = useKeys();
  return useQuery({
    queryKey: key("guides"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/guides", { signal })),
  });
}

export function useSources() {
  const key = useKeys();
  return useQuery({
    queryKey: key("sources"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/sources", { signal })),
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === "processing") ? 2000 : false),
  });
}

/**
 * A step in the life of a guide or a translation. The answer is the new state of the same thing,
 * and everything else that was loaded for this client may be out of date.
 */
export function useStep<T extends Version | Translation>(kind: "version" | "translation", id: string, after?: (now: T) => void) {
  const key = useKeys();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (step: () => Promise<T>) => step(),
    onSuccess: async (now) => {
      queries.setQueryData(key(kind, id), now);
      after?.(now);
      await queries.invalidateQueries({ queryKey: key() });
    },
  });
}

/** For changes whose answer is not shown directly. */
export function useChange<T>(after?: (result: T) => void) {
  const key = useKeys();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (change: () => Promise<T>) => change(),
    onSuccess: async (result) => {
      after?.(result);
      await queries.invalidateQueries({ queryKey: key() });
    },
  });
}
