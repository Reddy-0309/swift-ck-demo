import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { ErrorNotice, Panel, Tag } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { client, unwrap } from "@/lib/api";
import { day } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { CertificateState } from "./certificates";
import { useLearnKeys } from "./parts";

export const levelName = (level: number) => `skills.level${Math.min(Math.max(level, 0), 3)}` as Key;

export function useMyCertificates() {
  const key = useLearnKeys();
  return useQuery({ queryKey: key("certificates"), queryFn: ({ signal }) => unwrap(client.GET("/api/learn/certificates", { signal })) });
}

/** Certificates and skills under the courses. Says nothing when there are none. */
export function Awards() {
  const { t, language } = useI18n();
  const key = useLearnKeys();
  const certificates = useMyCertificates();
  const skills = useQuery({ queryKey: key("skills"), queryFn: ({ signal }) => unwrap(client.GET("/api/learn/skills", { signal })) });
  return (
    <>
      <ErrorNotice error={certificates.error ?? skills.error} />
      {certificates.data && certificates.data.length > 0 && (
        <Panel title={t("cert.mine")}>
          <ul className="divide-y divide-line">
            {certificates.data.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2">
                <Link to={`/learn/certificates/${c.id}`} className="flex min-h-11 items-center font-semibold">
                  <In language={c.language}>{c.title}</In>
                </Link>
                <span className="flex flex-wrap items-center gap-x-4">
                  {c.expires_on && <span className="text-sm text-muted">{t("skills.until", { date: day(c.expires_on, language) })}</span>}
                  <CertificateState state={c.state} />
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {skills.data && skills.data.length > 0 && (
        <Panel title={t("skills.mine")}>
          <ul className="divide-y divide-line">
            {skills.data.map((s) => (
              <li key={s.name} className="grid gap-1 py-3 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h3>{s.name}</h3>
                  <Tag kind={s.held >= Math.max(s.needed, 1) ? "good" : "strong"}>{t(levelName(s.held))}</Tag>
                </div>
                {s.description && <p className="max-w-prose">{s.description}</p>}
                {s.needed > s.held && <p>{t("skills.need", { level: t(levelName(s.needed)) })}</p>}
                {s.lapsed && <p className="font-semibold text-danger">{t("skills.lapsed")}</p>}
                {s.lapses_on && <p className="text-sm text-muted">{t("skills.until", { date: day(s.lapses_on, language) })}</p>}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}
