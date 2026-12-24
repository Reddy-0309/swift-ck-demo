import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { client, unwrap, type Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export type Portal = Schemas["PortalOut"];

/** Whose address this is. Without an answer the page works as the common sign-in page. */
export function usePortalHere() {
  const { data, isLoading } = useQuery({
    queryKey: ["portal-at"],
    staleTime: 30 * 60_000,
    retry: 1,
    queryFn: ({ signal }) => unwrap(client.GET("/api/portal-at", { params: { query: { origin: location.origin } }, signal })),
  });
  return { org: data?.org, portal: data?.portal?.known ? data.portal : undefined, isLoading };
}

/** The look of the organisation whose code somebody typed, once they stop typing. */
export function usePortalOf(typed: string): Portal | undefined {
  const [org, setOrg] = useState("");
  useEffect(() => {
    const later = setTimeout(() => setOrg(typed.trim().toLowerCase()), 400);
    return () => clearTimeout(later);
  }, [typed]);
  const { data } = useQuery({
    enabled: org.length > 1,
    queryKey: ["portal-of", org],
    staleTime: 30 * 60_000,
    queryFn: ({ signal }) => unwrap(client.GET("/api/portal/{org}", { params: { path: { org } }, signal })),
  });
  return data?.known ? data : undefined;
}

/** The client's own words: in this language, else in its default language, else in English. */
export function usePortalWords(portal: Portal | undefined) {
  const { language } = useI18n();
  const order = [language, portal?.default_language ?? "en", "en"];
  return (part: "heading" | "welcome" | "help") => {
    const found = order.find((l) => portal?.words[l]?.[part]);
    return found ? { text: portal?.words[found]?.[part] ?? "", language: found } : null;
  };
}
