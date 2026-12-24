import { useQuery } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";

export function useSkills() {
  const key = useKeys();
  return useQuery({ queryKey: key("skills"), queryFn: ({ signal }) => unwrap(client.GET("/api/skills", { signal })) });
}
