import { Link } from "react-router";
import { useMe } from "@/app/session";
import { ErrorNotice, Loading, Notice, Page, Panel, Table } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import type { Schemas } from "@/lib/api";
import { day } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useOpenTasks } from "./data";
import { TaskFiles } from "./TaskFiles";
import { TaskNumbers, TaskStatus, TaskUpdate } from "./task";

function List({ title, empty, tasks }: { title: string; empty: string; tasks: Schemas["TaskListed"][] }) {
  const { t } = useI18n();
  return (
    <Panel title={title}>
      {tasks.length === 0 ? (
        <Notice>{empty}</Notice>
      ) : (
        <Table
          caption={title}
          rows={tasks}
          rowKey={(x) => x.id}
          columns={[
            {
              label: t("tasks.title"),
              cell: (x) => (
                <>
                  <span className="font-semibold">{x.title}</span>
                  <span className="flex flex-wrap gap-x-3 text-sm text-muted">
                    <TaskNumbers task={x} />
                  </span>
                </>
              ),
            },
            { label: t("tasks.status"), cell: (x) => <TaskStatus task={x} /> },
            { label: t("tasks.due"), cell: (x) => (x.due_on ? day(x.due_on, "en") : t("projects.noLaunch")) },
            { label: t("tasks.owner"), cell: (x) => x.owner ?? t("tasks.nobody") },
            {
              label: t("tasks.where"),
              cell: (x) => (
                <>
                  <Link to={`/projects/${x.project_id}/items/${x.deliverable_id}`}>{x.deliverable}</Link>
                  <span className="block text-sm text-muted">
                    {x.project} <bdi>{x.project_code}</bdi>, {x.stage}
                  </span>
                </>
              ),
            },
            { label: t("tasks.update"), cell: (x) => (
                <span className="flex flex-wrap gap-2">
                  <TaskUpdate task={x} />
                  <TaskFiles task={x} active />
                </span>
              ),
            },
          ]}
        />
      )}
    </Panel>
  );
}

function Workload({ people }: { people: Schemas["Workload"][] }) {
  const { t } = useI18n();
  return (
    <Panel title={t("tasks.workload")}>
      {people.length === 0 ? (
        <Notice>{t("tasks.noneOpen")}</Notice>
      ) : (
        <Table
          caption={t("tasks.workload")}
          rows={people}
          rowKey={(x) => x.name ?? ""}
          columns={[
            { label: t("tasks.person"), cell: (x) => x.name ?? t("tasks.nobody") },
            { label: t("tasks.openCount"), cell: (x) => x.open },
            { label: t("projects.overdue"), cell: (x) => x.overdue },
            { label: t("tasks.riskCount"), cell: (x) => x.risk },
            { label: t("tasks.hoursLeft"), cell: (x) => (x.unestimated ? t("tasks.hoursLeftMore", { n: x.hours, more: x.unestimated }) : x.hours) },
          ]}
        />
      )}
    </Panel>
  );
}

const VIEWS = ["mine", "all", "people"] as const;

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const view = useView(VIEWS);
  const found = useOpenTasks();
  const manage = can("project.manage");
  return (
    <Page title={t("nav.tasks")}>
      <Views label={t("tasks.views")} now={view} views={[["mine", "tasks.mine"], ["all", "tasks.all"], ...(manage ? ([["people", "tasks.workload"]] as const) : [])]} />
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {found.data && view === "mine" && <List title={t("tasks.mine")} empty={t("tasks.noneMine")} tasks={found.data.tasks.filter((x) => x.mine)} />}
      {found.data && view === "all" && <List title={t("tasks.all")} empty={t("tasks.noneOpen")} tasks={found.data.tasks} />}
      {found.data && view === "people" && manage && <Workload people={found.data.people} />}
    </Page>
  );
}
