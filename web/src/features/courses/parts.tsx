import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import { useId, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Button, Check, TextField } from "@/design/ui";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";

/** The parts of a large page. The choice is in the address, so it survives a reload. */
export function useView<V extends string>(views: readonly [V, ...V[]]): V {
  const [params] = useSearchParams();
  return views.find((v) => v === params.get("view")) ?? views[0];
}

export function Views({ label, views, now }: { label: string; views: readonly (readonly [string, Key])[]; now: string }) {
  const { t } = useI18n();
  return (
    <nav aria-label={label}>
      <ul className="flex flex-wrap gap-2">
        {views.map(([view, name]) => (
          <li key={view}>
            <Link
              to={`?view=${view}`}
              aria-current={view === now ? "page" : undefined}
              className={`flex min-h-11 items-center border-b-4 px-2 font-semibold ${view === now ? "border-accent text-ink" : "border-transparent text-muted"}`}
            >
              {t(name)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** A copy of the list with one item one place earlier or later. */
export function moved<T>(list: T[], at: number, by: 1 | -1): T[] {
  const out = [...list];
  const [item] = out.splice(at, 1);
  if (item !== undefined) out.splice(at + by, 0, item);
  return out;
}

/** Up, down and remove. ``name`` says which item, for people who hear the buttons. */
export function RowTools({ name, first, last, onMove, onRemove }: {
  name: string;
  first: boolean;
  last: boolean;
  onMove?: (by: 1 | -1) => void;
  onRemove: () => void;
}) {
  const { t } = useI18n();
  return (
    <div className="flex gap-2">
      {onMove && (
        <>
          <Button aria-label={t("courses.up", { name })} disabled={first} onClick={() => onMove(-1)}>
            <ArrowUp aria-hidden className="size-5" />
          </Button>
          <Button aria-label={t("courses.down", { name })} disabled={last} onClick={() => onMove(1)}>
            <ArrowDown aria-hidden className="size-5" />
          </Button>
        </>
      )}
      <Button aria-label={t("courses.remove", { name })} onClick={onRemove}>
        <Trash2 aria-hidden className="size-5" />
      </Button>
    </div>
  );
}

export interface Option {
  id: string;
  name: string;
  note?: string;
}

const SHOWN = 40;

/** Choose from a list that can be long: chosen items first, and a search for the rest. */
export function Picker({ label, options, chosen, onChange }: { label: string; options: Option[]; chosen: string[]; onChange: (ids: string[]) => void }) {
  const { t } = useI18n();
  const id = useId();
  const [query, setQuery] = useState("");
  const wanted = query.trim().toLowerCase();
  const picked = new Set(chosen);
  // Something chosen earlier can be gone by now. Show it, so that it can be taken out.
  const known = new Set(options.map((o) => o.id));
  const gone = chosen.filter((x) => !known.has(x)).map((x) => ({ id: x, name: t("courses.gone") }));
  const rest = options.filter((o) => !picked.has(o.id) && `${o.name} ${o.note ?? ""}`.toLowerCase().includes(wanted));
  const row = (o: Option) => (
    <li key={o.id}>
      <Check
        label={
          <>
            {o.name} {o.note && <bdi className="text-muted">{o.note}</bdi>}
          </>
        }
        checked={picked.has(o.id)}
        onChange={() => onChange(picked.has(o.id) ? chosen.filter((x) => x !== o.id) : [...chosen, o.id])}
      />
    </li>
  );
  return (
    <div role="group" aria-labelledby={id} className="grid gap-2">
      <p id={id} className="font-semibold">
        {label} <span className="font-normal text-muted">{t("courses.chosen", { n: chosen.length })}</span>
      </p>
      {options.length > 8 && <TextField type="search" label={t("courses.find")} value={query} onChange={(e) => setQuery(e.target.value)} />}
      {options.length === 0 && <p className="text-muted">{t("studio.none")}</p>}
      <ul className="max-h-72 overflow-y-auto">
        {gone.map(row)}
        {options.filter((o) => picked.has(o.id)).map(row)}
        {rest.slice(0, SHOWN).map(row)}
      </ul>
      {rest.length > SHOWN && <p className="text-sm text-muted">{t("courses.more", { n: rest.length - SHOWN })}</p>}
    </div>
  );
}
