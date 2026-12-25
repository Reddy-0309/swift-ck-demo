import { useState } from "react";
import { Link } from "react-router";
import { Notice, Panel, Table, Tag } from "@/design/ui";
import { day, wallTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { Project, Task } from "./data";
import { TaskStatus } from "./task";

type Planned = Task & { due_on: string };
const DAY = 86_400_000;
const number = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`) / DAY;
const iso = (n: number) => new Date(n * DAY).toISOString().slice(0, 10);
const planned = (x: Task): x is Planned => x.due_on !== null;
// The status is in words in the table. The colour only helps to scan the picture.
const FILL: Record<string, string> = { done: "fill-safe", overdue: "fill-danger", review: "fill-review", rework: "fill-review" };

/** From the first start to the last due date, and never without today. */
function scale(tasks: Planned[], today: string) {
  const days = [number(today), ...tasks.flatMap((x) => [number(x.due_on), ...(x.starts_on ? [number(x.starts_on)] : [])])];
  const [first, last] = [Math.min(...days) - 1, Math.max(...days) + 2];
  const at = (n: number) => ((n - first) / (last - first)) * 100;
  const step = Math.max(1, Math.ceil((last - first) / 4));
  const marks = [0, 1, 2, 3].map((i) => first + 1 + i * step).filter((n) => n < last);
  return { at, marks };
}

function Picture({ project, today }: { project: Project; today: string }) {
  const { at, marks } = scale(project.deliverables.flatMap((d) => d.tasks.filter(planned)), today);
  const now = `${at(number(today))}%`;
  const row = "grid gap-x-4 sm:grid-cols-[14rem_minmax(0,1fr)] sm:items-center";
  return (
    <div aria-hidden dir="ltr" className="grid gap-4">
      <div className={row}>
        <span />
        <svg className="h-5 w-full overflow-visible">
          {marks.map((n) => (
            <text key={n} x={`${at(n)}%`} y="14" className="fill-muted text-xs">
              {day(iso(n), "en")}
            </text>
          ))}
        </svg>
      </div>
      {project.deliverables.map((d) => {
        const tasks = d.tasks.filter(planned).sort((a, b) => number(a.starts_on ?? a.due_on) - number(b.starts_on ?? b.due_on));
        if (!tasks.length) return null;
        return (
          <div key={d.id}>
            <p className="font-semibold">{d.title}</p>
            {tasks.map((x) => (
              <div key={x.id} className={row}>
                <span className="min-w-0 truncate text-sm">{x.title}</span>
                <svg className="h-7 w-full overflow-visible border-b border-line">
                  {marks.map((n) => (
                    <line key={n} x1={`${at(n)}%`} x2={`${at(n)}%`} y1="0" y2="28" className="stroke-line" />
                  ))}
                  {x.starts_on ? (
                    <rect
                      x={`${at(number(x.starts_on))}%`} width={`${at(number(x.due_on) + 1) - at(number(x.starts_on))}%`} y="8" height="12" rx="2"
                      className={FILL[x.status] ?? "fill-mandatory"}
                    />
                  ) : (
                    <circle cx={`${at(number(x.due_on) + 0.5)}%`} cy="14" r="6" className={FILL[x.status] ?? "fill-mandatory"} />
                  )}
                  <line x1={now} x2={now} y1="0" y2="28" strokeWidth="2" className="stroke-ink" />
                </svg>
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

export function Timeline({ project }: { project: Project }) {
  const { t } = useI18n();
  const [today] = useState(() => wallTime(Date.now(), project.timezone).slice(0, 10));
  const all = project.deliverables.flatMap((d) => d.tasks.map((task) => ({ ...task, item: d })));
  const dated = all.filter((x) => x.due_on !== null).sort((a, b) => number(a.starts_on ?? a.due_on ?? "") - number(b.starts_on ?? b.due_on ?? ""));
  const undated = all.filter((x) => x.due_on === null);
  const title = { label: t("tasks.title"), cell: (x: (typeof all)[number]) => <span className="font-semibold">{x.title}</span> };
  const where = { label: t("projects.deliverable"), cell: (x: (typeof all)[number]) => <Link to={`/projects/${project.id}/items/${x.item.id}`}>{x.item.title}</Link> };
  const status = { label: t("tasks.status"), cell: (x: (typeof all)[number]) => <TaskStatus task={x} /> };
  return (
    <>
      <Panel title={t("projects.timeline")}>
        {dated.length === 0 ? (
          <Notice>{t("timeline.none")}</Notice>
        ) : (
          <>
            <p>
              {t("timeline.help")} {t("timeline.legend")}
            </p>
            <Picture project={project} today={today} />
            <h3 className="font-semibold">{t("timeline.table")}</h3>
            {dated.some((x) => x.too_early) && <p>{t("needs.earlyHelp")}</p>}
            <Table
              caption={t("projects.timeline")}
              rows={dated}
              rowKey={(x) => x.id}
              columns={[
                title,
                where,
                { label: t("timeline.starts"), cell: (x) => (x.starts_on ? day(x.starts_on, "en") : t("projects.noLaunch")) },
                { label: t("tasks.due"), cell: (x) => (x.due_on ? day(x.due_on, "en") : "") },
                status,
                {
                  label: t("timeline.waits"),
                  cell: (x) => (
                    <span className="inline-flex flex-wrap gap-2">
                      {x.waits_for.length ? x.waits_for.join(", ") : t("studio.none")}
                      {x.too_early && <Tag kind="bad">{t("needs.early")}</Tag>}
                    </span>
                  ),
                },
              ]}
            />
          </>
        )}
      </Panel>
      {undated.length > 0 && (
        <Panel title={t("timeline.undated")}>
          <Table caption={t("timeline.undated")} rows={undated} rowKey={(x) => x.id} columns={[title, where, status]} />
        </Panel>
      )}
    </>
  );
}
