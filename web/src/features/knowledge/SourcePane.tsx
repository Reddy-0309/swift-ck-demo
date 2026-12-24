import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Button, ErrorNotice, Loading, Notice } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { direction, useI18n } from "@/lib/i18n";
import { useKeys } from "./data";

export interface Span {
  page: number;
  start: number;
  end: number;
}

interface TextLine {
  start: number;
  end: number;
  text: string;
}

export function linesOf(text: string): TextLine[] {
  let at = 0;
  return text.split("\n").map((line) => {
    const start = at;
    at += line.length + 1;
    return { start, end: start + line.length, text: line };
  });
}

type PageData = Schemas["PageOut"];

/** The page as it was scanned, with the passage outlined. */
function Scan({ page, span }: { page: PageData; span: Span | null }) {
  const { t } = useI18n();
  if (!page.image_url) return null;
  const marked = page.lines.filter((l) => l.box && span?.page === page.number && l.s < span.end && l.e > span.start);
  return (
    <div className="relative mb-3 border border-line">
      <img src={page.image_url} alt={t("source.scan", { page: page.number })} className="block w-full" />
      <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full">
        {marked.map((l) => {
          const [x = 0, y = 0, w = 0, h = 0] = l.box ?? [];
          return (
            <rect key={l.s} x={x} y={y} width={w} height={h} fill="var(--warning)" fillOpacity="0.3" stroke="var(--ink)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
          );
        })}
      </svg>
    </div>
  );
}

function Lines({ page, span, language, onPick }: { page: PageData; span: Span | null; language: string; onPick?: ((line: TextLine) => void) | undefined }) {
  const mark = useRef<HTMLElement>(null);
  const here = span?.page === page.number ? span : null;
  // Scrolls the pane only. scrollIntoView would also move the page away from the block being edited.
  useEffect(() => {
    const pane = mark.current?.closest(".source-text");
    if (!mark.current || !pane) return;
    const [at, box] = [mark.current.getBoundingClientRect(), pane.getBoundingClientRect()];
    pane.scrollTop += at.top - box.top - box.height / 3;
  }, [here?.start, here?.end, page.number]);
  let marked = false;
  return (
    <div lang={language} dir={direction(language)} className="grid">
      {linesOf(page.text).map((line) => {
        const from = here ? Math.max(here.start, line.start) : 0;
        const to = here ? Math.min(here.end, line.end) : 0;
        const inside = here !== null && from < to;
        const first = inside && !marked;
        marked ||= inside;
        const words = inside ? (
          <>
            {page.text.slice(line.start, from)}
            <mark ref={first ? mark : undefined} className="border-b-2 border-ink bg-warning/30 text-ink">
              {page.text.slice(from, to)}
            </mark>
            {page.text.slice(to, line.end)}
          </>
        ) : (
          line.text
        );
        if (!onPick || !line.text.trim()) {
          return (
            <p key={line.start} className="min-h-3 px-1">
              {words}
            </p>
          );
        }
        return (
          <button key={line.start} type="button" aria-pressed={inside} onClick={() => onPick(line)} className="min-h-11 px-1 text-start underline decoration-line underline-offset-4 hover:bg-paper">
            {words}
          </button>
        );
      })}
    </div>
  );
}

/**
 * The client's document beside the guide. It follows the block that has the focus. While a passage
 * is being chosen, each line is a button, so this also works without a mouse.
 */
export function SourcePane({
  sourceId,
  label,
  language,
  span,
  picking,
}: {
  sourceId: string;
  label: string;
  language: string;
  span: Span | null;
  picking?: { number: number; onUse: (span: Span) => void; onCancel: () => void } | undefined;
}) {
  const { t } = useI18n();
  const key = useKeys();
  const [chosen, setChosen] = useState<number | null>(null);
  const [followed, setFollowed] = useState<Span | null>(null);
  const [range, setRange] = useState<Span | null>(null);
  const pages = useQuery({
    queryKey: key("pages", sourceId),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/sources/{source_id}/pages", { params: { path: { source_id: sourceId } }, signal })),
    staleTime: 4 * 60_000, // the picture links work for a few minutes
  });
  if (span !== followed) {
    setFollowed(span);
    setChosen(null);
  }
  const total = pages.data?.length ?? 0;
  const number = chosen ?? span?.page ?? 1;
  const page = pages.data?.find((p) => p.number === number);
  const pick = (line: TextLine) =>
    setRange((r) =>
      r?.page === number && line.start > r.start && r.end !== line.end
        ? { ...r, end: line.end }
        : { page: number, start: line.start, end: line.end },
    );
  return (
    <section aria-label={t("source.title", { name: label })} className="sticky top-0 z-10 grid max-h-[38dvh] grid-rows-[auto_1fr] rounded-lg border border-control bg-surface lg:top-3 lg:max-h-[calc(100dvh-1.5rem)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-1.5">
        <h2 className="text-base">
          <bdi>{label}</bdi>
        </h2>
        {total > 1 && (
          <div className="flex items-center gap-2">
            <Button disabled={number <= 1} aria-label={t("source.previous")} onClick={() => setChosen(number - 1)}>
              <span aria-hidden>‹</span>
            </Button>
            <span role="status">{t("source.pageOf", { page: number, total })}</span>
            <Button disabled={number >= total} aria-label={t("source.next")} onClick={() => setChosen(number + 1)}>
              <span aria-hidden>›</span>
            </Button>
          </div>
        )}
      </div>
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling area needs the keyboard */}
      <div role="region" aria-label={t("source.pageOf", { page: number, total })} tabIndex={0} className="source-text overflow-auto p-3">
        {picking && (
          <Notice>
            <p>{t("source.pick", { number: picking.number })}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button kind="primary" disabled={!range} onClick={() => range && picking.onUse(range)}>
                {t("source.use")}
              </Button>
              <Button onClick={picking.onCancel}>{t("app.cancel")}</Button>
            </div>
          </Notice>
        )}
        {pages.error && <ErrorNotice error={pages.error} onRetry={() => void pages.refetch()} />}
        {pages.isPending && <Loading />}
        {page && (
          <>
            {page.low_confidence && <Notice kind="error">{t("source.unsure", { confidence: page.confidence ?? 0 })}</Notice>}
            <Scan page={page} span={picking ? range : span} />
            {page.text.trim() ? (
              <Lines page={page} span={picking ? range : span} language={language} onPick={picking && pick} />
            ) : (
              <p className="text-muted">{t("source.empty")}</p>
            )}
          </>
        )}
      </div>
    </section>
  );
}
