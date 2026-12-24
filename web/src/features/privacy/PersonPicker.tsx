import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";
import { ErrorNotice, TextField } from "@/design/ui";
import { useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Finds one person. The radio buttons carry the name ``user_id``, for the form around it. */
export function PersonPicker() {
  const { t } = useI18n();
  const key = useKeys();
  const [search, setSearch] = useState("");
  const term = useDeferredValue(search.trim());
  const found = useQuery({
    queryKey: key("pick-person", term),
    queryFn: ({ signal }) => unwrap(client.GET("/api/users", { params: { query: { search: term, limit: 8 } }, signal })),
    enabled: term.length > 1,
    placeholderData: keepPreviousData,
  });
  return (
    <fieldset className="grid gap-2">
      <legend className="font-semibold">{t("privacy.person")}</legend>
      <TextField type="search" label={t("people.search")} value={search} onChange={(e) => setSearch(e.target.value)} />
      <ErrorNotice error={found.error} />
      {term.length > 1 && found.data?.items.length === 0 && <p role="status">{t("privacy.nobody")}</p>}
      {term.length > 1 &&
        found.data?.items.map((p) => (
          <label key={p.id} className="flex min-h-11 items-center gap-3">
            <input type="radio" name="user_id" value={p.id} required className="size-5 accent-brand" />
            <bdi>{p.display_name}</bdi>
            <bdi className="text-sm text-muted">{p.login_id}</bdi>
          </label>
        ))}
    </fieldset>
  );
}
