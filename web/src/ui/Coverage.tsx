import { LANGUAGES } from "../lib/types";

/** Eight squares, one per language: green approved, amber awaiting approval, grey not started. */
export function Coverage({ languages }: { languages: Record<string, string> | [string, string][] }) {
  const map = Array.isArray(languages) ? Object.fromEntries(languages) : languages;
  const approved = LANGUAGES.filter((l) => map[l] === "approved").length;
  return (
    <span className="row" title={`${approved} of ${LANGUAGES.length} languages approved`}>
      <span className="coverage" aria-hidden="true">
        {LANGUAGES.map((l) => (
          <i key={l} className={map[l] === "approved" ? "on" : map[l] ? "pending" : ""} />
        ))}
      </span>
      <span className="small muted num">{approved}/8</span>
    </span>
  );
}
