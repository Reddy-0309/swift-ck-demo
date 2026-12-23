import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ErrorNotice, Loading, SelectField, Tag } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { languageName, named } from "@/lib/content";
import { useI18n } from "@/lib/i18n";
import { useKeys } from "./data";
import { In, LanguageName } from "./parts";

type Pieces = Schemas["PieceOut"][];

/** Struck through or underlined as well as coloured, and said aloud for screen readers. */
function Words({ pieces }: { pieces: Pieces }) {
  const { t } = useI18n();
  return (
    <>
      {pieces.map((p, i) => {
        if (p.op === "same") return <span key={i}>{p.text}</span>;
        const Change = p.op === "added" ? "ins" : "del";
        return (
          <Change key={i} className={p.op === "added" ? "bg-safe/10 text-safe decoration-2" : "bg-danger/10 text-danger decoration-2"}>
            <span lang="en" className="sr-only"> [{t(p.op === "added" ? "impact.added" : "impact.removed")}: </span>
            {p.text}
            <span className="sr-only">] </span>
          </Change>
        );
      })}
    </>
  );
}

const changed = (pieces: Pieces) => pieces.some((p) => p.op !== "same");

function LanguageDiff({ diff }: { diff: Schemas["LanguageDiffOut"] }) {
  const { t } = useI18n();
  const rows = diff.rows.filter((r) => r.status !== "same" || r.moved);
  const head = [diff.title, diff.escalation_route].filter(changed);
  if (rows.length === 0 && head.length === 0) return <p>{t("impact.same")}</p>;
  return (
    <ul className="grid gap-2">
      {head.map((pieces, i) => (
        <li key={i} className="border-s-4 border-control ps-3 font-semibold">
          <In language={diff.language}>
            <Words pieces={pieces} />
          </In>
        </li>
      ))}
      {rows.map((r, i) => (
        <li key={r.key ?? i} className="border-s-4 border-control ps-3">
          <p className="flex flex-wrap gap-1.5">
            <Tag>{named(t, "block", r.type ?? r.type_before ?? "")}</Tag>
            {(r.status === "added" || r.status === "removed") && (
              <Tag kind={r.status === "added" ? "good" : "bad"}>{t(`impact.${r.status}`)}</Tag>
            )}
            {r.moved && <Tag>{t("impact.moved")}</Tag>}
            {r.type && r.type_before && r.type !== r.type_before && (
              <Tag kind="strong">{t("impact.typeChanged", { type: named(t, "block", r.type_before) })}</Tag>
            )}
          </p>
          <p lang={diff.language} dir="auto">
            <Words pieces={r.pieces} />
          </p>
        </li>
      ))}
    </ul>
  );
}

/** What changes and who is affected, shown before anybody confirms. */
export function Impact({ versionId }: { versionId: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const [chosen, setChosen] = useState("");
  const impact = useQuery({
    queryKey: key("impact", versionId),
    queryFn: ({ signal }) =>
      unwrap(client.GET("/api/versions/{version_id}/impact", { params: { path: { version_id: versionId } }, signal })),
  });
  if (impact.error) return <ErrorNotice error={impact.error} onRetry={() => void impact.refetch()} />;
  if (!impact.data) return <Loading />;
  const { compared_with: before, languages, languages_lost: lost, media, media_effect, dependents } = impact.data;
  const diff = languages.find((d) => d.language === chosen) ?? languages[0];
  return (
    <div className="grid gap-4">
      {before ? (
        <>
          <p>{t("impact.against", { number: before.number })}</p>
          {languages.length > 1 && (
            <SelectField label={t("impact.language")} value={diff?.language} onChange={(e) => setChosen(e.target.value)}>
              {languages.map((d) => (
                <option key={d.language} value={d.language} lang={d.language}>
                  {languageName(d.language)}
                </option>
              ))}
            </SelectField>
          )}
          {diff && <LanguageDiff diff={diff} />}
        </>
      ) : (
        <p>{t("impact.first")}</p>
      )}
      {lost.length > 0 && (
        <p className="border-s-4 border-danger ps-3">
          {t("impact.languagesLost")}{" "}
          {lost.map((code, i) => (
            <span key={code}>
              {i > 0 && ", "}
              <LanguageName code={code} />
            </span>
          ))}
        </p>
      )}
      {media.length > 0 && (
        <div>
          <p>
            {t("impact.media")} {t(media_effect === "minor" ? "impact.mediaMinor" : "impact.mediaStale")}
          </p>
          <ul className="ms-5 list-disc">
            {media.map((m) => (
              <li key={m.id}>
                {named(t, "media.kind", m.kind)}: <In language={m.language}>{m.title}</In> (<LanguageName code={m.language} />)
              </li>
            ))}
          </ul>
        </div>
      )}
      {dependents.length > 0 && (
        <div>
          <p>{t("impact.uses")}</p>
          <ul className="ms-5 list-disc">
            {dependents.map((d) => (
              <li key={d.kind}>
                {named(t, "depends", d.kind)}: {d.hidden ? t("impact.hidden", { count: d.count }) : d.names.join(", ")}
              </li>
            ))}
          </ul>
        </div>
      )}
      {media.length === 0 && dependents.length === 0 && lost.length === 0 && <p>{t("impact.nothing")}</p>}
    </div>
  );
}
