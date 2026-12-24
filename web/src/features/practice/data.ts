import { useQuery } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";

export type Attempt = Schemas["AttemptOut"];
export type Scenario = Schemas["ScenarioOut"];
export type Version = Schemas["ScenarioVersionOut"];
type Filled<T, K extends keyof T> = Omit<T, K> & Required<Pick<T, K>>;
export type Rule = Required<Schemas["ScenarioRule"]>;
export type Option = Required<Schemas["Option"]>;
export type Scene = Filled<Omit<Schemas["ScenarioScene"], "choices">, "text" | "hint"> & { choices: Option[] };
export type Body = { situation: string; pass_mark: number; rules: Rule[]; scenes: Scene[]; start: string | null; independent_start: string | null };

/** The service always sends every part. The generated type cannot say so, because a form may leave some out. */
export const bodyOf = (v: Version): Body => v.body as Body;

export function useScenarios() {
  const key = useKeys();
  return useQuery({ queryKey: key("scenarios"), queryFn: ({ signal }) => unwrap(client.GET("/api/scenarios", { signal })) });
}

export function useScenario(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("scenario", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/scenarios/{scenario_id}", { params: { path: { scenario_id: id } }, signal })),
  });
}

export function useCitable(language: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("citable", language),
    queryFn: ({ signal }) => unwrap(client.GET("/api/scenario-guides", { params: { query: { language } }, signal })),
  });
}

export function useReadiness() {
  const key = useKeys();
  return useQuery({ queryKey: key("readiness"), queryFn: ({ signal }) => unwrap(client.GET("/api/readiness", { signal })) });
}

/** A key that no other item has. */
export function newKey(prefix: string, used: { key: string }[]): string {
  let n = used.length + 1;
  while (used.some((x) => x.key === `${prefix}${n}`)) n += 1;
  return `${prefix}${n}`;
}
