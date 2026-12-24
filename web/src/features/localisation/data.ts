import { useQuery } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";

export type StringTable = Schemas["TableOut"];
export type Sheet = Schemas["LanguageOut"];
export type Entry = Schemas["StringOut"];

export function useTables() {
  const key = useKeys();
  return useQuery({ queryKey: key("strings"), queryFn: ({ signal }) => unwrap(client.GET("/api/string-tables", { signal })) });
}

export function useSheet(tableId: string, language: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("strings", tableId, language),
    queryFn: ({ signal }) => unwrap(client.GET("/api/string-tables/{table_id}/{language}", { params: { path: { table_id: tableId, language } }, signal })),
  });
}

export function useTerms() {
  const key = useKeys();
  return useQuery({ queryKey: key("glossary"), queryFn: ({ signal }) => unwrap(client.GET("/api/glossary", { signal })) });
}

export function useVoice() {
  const key = useKeys();
  return useQuery({ queryKey: key("voice"), staleTime: 4 * 60_000, queryFn: ({ signal }) => unwrap(client.GET("/api/voice-items", { signal })) });
}

export function saveFile(filename: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
