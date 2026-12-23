import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, Tag, TextArea, TextField } from "@/design/ui";
import { RowTools, useView, Views } from "@/features/courses/parts";
import { useChange, useKeys } from "@/features/knowledge/data";
import { levelName } from "@/features/learn/Awards";
import { CertificateState } from "@/features/learn/certificates";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { useSkills } from "./data";

type Certificate = Schemas["CertificateRow"];
type Skill = Schemas["SkillOut"];
const REASONS = ["error", "misconduct", "course_faulty"] as const;
const SHOWN = 50;
const LEVELS = [1, 2, 3];

function RevokeDialog({ row, onClose }: { row: Certificate; onClose: () => void }) {
  const { t } = useI18n();
  const revoke = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const reason = REASONS.find((r) => r === formValues(e.currentTarget)["reason"]);
    if (reason && !revoke.isPending) revoke.mutate(() => unwrap(client.POST("/api/certificates/{certificate_id}/revoke", { params: { path: { certificate_id: row.id } }, body: { reason } })));
  };
  return (
    <Dialog title={t("awards.revokeOf", { number: row.label })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <p>
          {row.holder}, {row.title}
        </p>
        <p>{t("awards.revokeHelp")}</p>
        <SelectField name="reason" required label={t("awards.reason")} defaultValue="">
          <option value="">{t("courses.choose")}</option>
          {REASONS.map((r) => (
            <option key={r} value={r}>
              {t(`revoked.${r}`)}
            </option>
          ))}
        </SelectField>
        <ErrorNotice error={revoke.error} />
        <div>
          <Button type="submit" kind="danger" busy={revoke.isPending}>
            {t("awards.revoke")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Certificates() {
  const { t, language } = useI18n();
  const { can } = useMe();
  const key = useKeys();
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<Certificate | null>(null);
  const list = useQuery({
    queryKey: key("certificates", search, offset),
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) => unwrap(client.GET("/api/certificates", { params: { query: { search, offset, limit: SHOWN } }, signal })),
  });
  const total = list.data?.total ?? 0;
  return (
    <Panel title={t("awards.certificates")}>
      <form
        role="search"
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
          e.preventDefault();
          setOffset(0);
          setSearch(formValues(e.currentTarget)["search"] ?? "");
        }}
      >
        <div className="min-w-52 grow">
          <TextField name="search" type="search" maxLength={100} label={t("awards.find")} />
        </div>
        <Button type="submit">{t("awards.search")}</Button>
      </form>
      {open && <RevokeDialog row={open} onClose={() => setOpen(null)} />}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data && total === 0 && <p>{t(search ? "awards.none" : "awards.noneYet")}</p>}
      {list.data && total > 0 && (
        <>
          <Table
            caption={t("awards.certificates")}
            rows={list.data.items}
            rowKey={(c) => c.id}
            columns={[
              { label: t("cert.number"), cell: (c) => <bdi>{c.label}</bdi> },
              {
                label: t("awards.holder"),
                cell: (c) => (
                  <>
                    {c.holder} <bdi className="text-muted">{c.login_id}</bdi>
                  </>
                ),
              },
              { label: t("verify.course"), cell: (c) => c.title },
              { label: t("cert.issued"), cell: (c) => day(c.issued_at, language) },
              { label: t("cert.until"), cell: (c) => (c.expires_on ? day(c.expires_on, language) : t("studio.none")) },
              {
                label: t("awards.state"),
                cell: (c) => (
                  <>
                    <CertificateState state={c.state} />
                    {c.revoked_for && <span className="block text-sm">{named(t, "revoked", c.revoked_for)}</span>}
                  </>
                ),
              },
              {
                label: t("enrol.actions"),
                cell: (c) =>
                  can("enrolment.manage") &&
                  c.state !== "revoked" && (
                    <Button aria-label={t("awards.revokeOf", { number: c.label })} onClick={() => setOpen(c)}>
                      {t("awards.revoke")}
                    </Button>
                  ),
              },
            ]}
          />
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-muted">{t("awards.showing", { from: offset + 1, to: Math.min(offset + SHOWN, total), total })}</p>
            {offset > 0 && <Button onClick={() => setOffset(offset - SHOWN)}>{t("awards.earlier")}</Button>}
            {offset + SHOWN < total && <Button onClick={() => setOffset(offset + SHOWN)}>{t("awards.later")}</Button>}
          </div>
        </>
      )}
    </Panel>
  );
}

function Matrix() {
  const { t, language } = useI18n();
  const key = useKeys();
  const [role, setRole] = useState("");
  const query = useQuery({
    queryKey: key("skill-matrix", role),
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) => unwrap(client.GET("/api/skill-matrix", { params: { query: role ? { work_role: role } : {} }, signal })),
  });
  const data = query.data;
  const roles = [...new Set(data?.skills.flatMap((s) => s.needs.map((n) => n.work_role)))].sort();
  return (
    <Panel title={t("awards.matrix")}>
      {query.error && <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />}
      {query.isPending && <Loading />}
      {data && (
        <>
          <div className="max-w-xs">
            <SelectField label={t("matrix.role")} value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">{t("matrix.all")}</option>
              {roles.map((r) => (
                <option key={r}>{r}</option>
              ))}
            </SelectField>
          </div>
          {data.more && <Notice>{t("matrix.more")}</Notice>}
          {data.rows.length === 0 || data.skills.length === 0 ? (
            <p>{t(data.skills.length === 0 ? "skill.none" : "matrix.none")}</p>
          ) : (
            <div className="overflow-x-auto">
              <Table
                caption={t("awards.matrix")}
                rows={data.rows}
                rowKey={(r) => r.user_id}
                columns={[
                  {
                    label: t("awards.holder"),
                    cell: (r) => (
                      <>
                        {r.name} {r.work_role && <bdi className="text-muted">{r.work_role}</bdi>}
                      </>
                    ),
                  },
                  ...data.skills.map((s) => ({
                    label: s.name,
                    cell: (r: Schemas["SkillRow"]) => {
                      const cell = r.cells.find((c) => c.skill_id === s.id);
                      if (!cell || (cell.held === 0 && cell.needed === 0 && !cell.lapsed)) return <span className="text-muted">{t("studio.none")}</span>;
                      const short = cell.held < cell.needed;
                      return (
                        <>
                          <Tag kind={short ? "bad" : "good"}>
                            {t(levelName(cell.held))}
                            {cell.lapsed && ` (${t("matrix.expired")})`}
                          </Tag>
                          {short && <span className="block text-sm">{t("matrix.needs", { level: t(levelName(cell.needed)) })}</span>}
                          {cell.lapses_on && <span className="block text-sm text-muted">{t("skills.until", { date: day(cell.lapses_on, language) })}</span>}
                        </>
                      );
                    },
                  })),
                ]}
              />
            </div>
          )}
        </>
      )}
    </Panel>
  );
}

function SkillDialog({ skill, onClose }: { skill: Skill | null; onClose: () => void }) {
  const { t } = useI18n();
  const [needs, setNeeds] = useState(skill?.needs ?? []);
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { name: v["name"] ?? "", description: v["description"] ?? "", needs, row_version: skill?.row_version ?? 0 };
    if (save.isPending) return;
    save.mutate(() => unwrap(skill ? client.PUT("/api/skills/{skill_id}", { params: { path: { skill_id: skill.id } }, body }) : client.POST("/api/skills", { body })));
  };
  return (
    <Dialog title={t(skill ? "skill.change" : "skill.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <TextField name="name" required maxLength={120} label={t("skill.name")} defaultValue={skill?.name} />
        <TextArea name="description" maxLength={2000} label={t("courses.description")} defaultValue={skill?.description} />
        <fieldset className="grid gap-3">
          <legend className="font-semibold">{t("skill.needs")}</legend>
          {needs.map((n, i) => (
            <div key={i} className="flex flex-wrap items-end gap-3">
              <div className="min-w-40 grow">
                <TextField required maxLength={64} label={t("skill.role", { n: i + 1 })} value={n.work_role} onChange={(e) => setNeeds(needs.map((x, j) => (i === j ? { ...x, work_role: e.target.value } : x)))} />
              </div>
              <SelectField label={t("skill.needed")} value={n.level} onChange={(e) => setNeeds(needs.map((x, j) => (i === j ? { ...x, level: Number(e.target.value) } : x)))}>
                {LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {t(levelName(l))}
                  </option>
                ))}
              </SelectField>
              <RowTools name={n.work_role || t("skill.role", { n: i + 1 })} first last onRemove={() => setNeeds(needs.filter((_, j) => j !== i))} />
            </div>
          ))}
          <div>
            <Button onClick={() => setNeeds([...needs, { work_role: "", level: 1 }])}>{t("skill.addRole")}</Button>
          </div>
        </fieldset>
        <ErrorNotice error={save.error} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Skills() {
  const { t } = useI18n();
  const list = useSkills();
  const [open, setOpen] = useState<Skill | "new" | null>(null);
  const remove = useChange<unknown>();
  return (
    <Panel title={t("awards.skills")}>
      <div>
        <Button kind="primary" onClick={() => setOpen("new")}>
          {t("skill.new")}
        </Button>
      </div>
      {open && <SkillDialog skill={open === "new" ? null : open} onClose={() => setOpen(null)} />}
      <ErrorNotice error={remove.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("skill.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((s) => (
          <li key={s.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
            <div>
              <h3>{s.name}</h3>
              {s.description && <p className="max-w-prose">{s.description}</p>}
              <p className="text-muted">{s.needs.length === 0 ? t("skill.nobody") : s.needs.map((n) => t("skill.need", { role: n.work_role, level: t(levelName(n.level)) })).join(", ")}</p>
            </div>
            <div className="flex gap-2">
              <Button aria-label={t("enrol.changeOf", { name: s.name })} onClick={() => setOpen(s)}>
                {t("enrol.change")}
              </Button>
              <Button
                aria-label={t("courses.remove", { name: s.name })}
                busy={remove.isPending}
                onClick={() => {
                  if (confirm(t("skill.removeSure", { name: s.name }))) remove.mutate(() => unwrap(client.DELETE("/api/skills/{skill_id}", { params: { path: { skill_id: s.id } } })));
                }}
              >
                {t("enrol.remove")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const see = can("enrolment.manage") || can("analytics.view");
  const wanted = useView(["certificates", "matrix", "skills"]);
  const allowed: (readonly [string, Key])[] = [
    ...(see ? ([["certificates", "awards.certificates"], ["matrix", "awards.matrix"]] as const) : []),
    ...(can("course.manage") ? ([["skills", "awards.skills"]] as const) : []),
  ];
  const view = allowed.some(([v]) => v === wanted) ? wanted : "skills";
  return (
    <Page title={t("nav.awards")}>
      {allowed.length > 1 && <Views label={t("nav.awards")} views={allowed} now={view} />}
      {view === "certificates" && <Certificates />}
      {view === "matrix" && <Matrix />}
      {view === "skills" && <Skills />}
    </Page>
  );
}
