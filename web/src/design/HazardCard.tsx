import type { ReactNode } from "react";
import { direction, translate, type Language } from "@/lib/i18n";

export type Hazard = "danger" | "warning" | "mandatory" | "prohibited" | "safe";

/** Shapes follow ISO 7010, so the kind is clear without colour and without reading. */
function Sign({ kind }: { kind: Hazard }) {
  const mark = <path d="M20 13v10M20 27.5v.5" strokeWidth="4" strokeLinecap="round" />;
  return (
    <svg viewBox="0 0 40 40" aria-hidden className="size-14 shrink-0" fill="none">
      {kind === "warning" && (
        <>
          <path d="M20 4 37 34H3Z" fill="var(--warning)" stroke="var(--ink)" strokeWidth="2.5" strokeLinejoin="round" />
          <g stroke="var(--ink)" transform="translate(0 2)">
            {mark}
          </g>
        </>
      )}
      {kind === "danger" && (
        <>
          <path d="M13 3h14l10 10v14L27 37H13L3 27V13Z" fill="var(--danger)" />
          <g stroke="#fff">{mark}</g>
        </>
      )}
      {kind === "mandatory" && (
        <>
          <circle cx="20" cy="20" r="17" fill="var(--mandatory)" />
          <g stroke="#fff">{mark}</g>
        </>
      )}
      {kind === "prohibited" && (
        <g stroke="var(--danger)" strokeWidth="4">
          <circle cx="20" cy="20" r="15" fill="#fff" />
          <path d="m9.5 9.5 21 21" />
        </g>
      )}
      {kind === "safe" && (
        <>
          <rect x="3" y="3" width="34" height="34" rx="2" fill="var(--safe)" />
          <path d="m11 20.5 6.5 6.5L29.5 14" stroke="#fff" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" />
        </>
      )}
    </svg>
  );
}

const EDGE: Record<Hazard, string> = {
  danger: "border-s-danger",
  warning: "border-s-warning",
  mandatory: "border-s-mandatory",
  prohibited: "border-s-danger",
  safe: "border-s-safe",
};

/**
 * ``language`` is the language of the guidance. The heading follows it, not the interface, so the
 * whole card reads in one language and one direction.
 */
export function HazardCard({
  kind,
  language,
  textLanguage = language,
  children,
}: {
  kind: Hazard;
  language: Language;
  /** When the text is in a language that the interface does not have. */
  textLanguage?: string;
  children: ReactNode;
}) {
  return (
    <div
      role="note"
      lang={textLanguage}
      dir={direction(textLanguage)}
      className={`flex gap-4 rounded-md border border-s-8 border-control bg-surface p-4 ${EDGE[kind]}`}
    >
      <Sign kind={kind} />
      <div className="min-w-0">
        <p lang={language} className="font-bold">{translate(language, `hazard.${kind}`)}</p>
        <div>{children}</div>
      </div>
    </div>
  );
}
