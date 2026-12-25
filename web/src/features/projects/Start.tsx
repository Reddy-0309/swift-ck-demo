import { useQuery } from "@tanstack/react-query";
import { type SubmitEvent } from "react";
import { useConfirmed } from "@/app/confirm";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Panel, SelectField, Tag, TextArea } from "@/design/ui";
import { useChange, useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Project } from "./data";

function LinkOrder({ project }: { project: Project }) {
  const { t } = useI18n();
  const key = useKeys();
  const orders = useQuery({ queryKey: key("project-orders"), queryFn: ({ signal }) => unwrap(client.GET("/api/project-orders", { signal })) });
  const link = useChange<unknown>();
  if (orders.error) return <ErrorNotice error={orders.error} onRetry={() => void orders.refetch()} />;
  if (!orders.data) return <Loading />;
  if (orders.data.length === 0) return <Notice>{t("start.noOrders")}</Notice>;
  return (
    <form
      className="grid max-w-prose gap-3"
      onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
        e.preventDefault();
        const body = { order_id: formValues(e.currentTarget)["order"] ?? "", row_version: project.row_version };
        if (!link.isPending) link.mutate(() => unwrap(client.PUT("/api/projects/{project_id}/order", { params: { path: { project_id: project.id } }, body })));
      }}
    >
      <SelectField name="order" label={t("start.choose")} hint={t("start.chooseHint")}>
        {orders.data.map((o) => (
          <option key={o.id} value={o.id}>
            {`${o.reference}, ${o.quotation}: ${o.title}`}
          </option>
        ))}
      </SelectField>
      <ErrorNotice error={link.error} />
      <div>
        <Button type="submit" kind="primary" busy={link.isPending}>
          {t("start.link")}
        </Button>
      </div>
    </form>
  );
}

function Waive({ project }: { project: Project }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const waive = useConfirmed(
    (body: Schemas["StartWaive"]) => unwrap(client.POST("/api/projects/{project_id}/waive-start", { params: { path: { project_id: project.id } }, body })),
    () => void refresh(),
  );
  return (
    <>
      <form
        className="grid max-w-prose gap-3"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          waive.mutate({ reason: formValues(e.currentTarget)["reason"] ?? "", row_version: project.row_version });
        }}
      >
        <TextArea name="reason" label={t("start.why")} hint={t("start.whyHint")} maxLength={2000} required />
        <ErrorNotice error={waive.error} />
        <div>
          <Button type="submit" busy={waive.isPending}>
            {t("start.waive")}
          </Button>
        </div>
      </form>
      {waive.dialog}
    </>
  );
}

/** Whether work may go beyond the first stage. Projects from before this rule show nothing. */
export function Start({ project }: { project: Project }) {
  const { t } = useI18n();
  const { can } = useMe();
  const { start } = project;
  if (!start.needed) return null;
  if (start.missing.length === 0) {
    return (
      <p className="text-sm text-muted">
        {start.waived_at
          ? t("start.waived", { by: start.waived_by ?? t("order.somebody"), when: dateTime(start.waived_at, "en"), why: start.waived_reason })
          : start.order && t("start.ready", { order: start.order.reference, quote: start.order.quotation })}
      </p>
    );
  }
  const mark = (done: boolean) => <Tag kind={done ? "good" : "strong"}>{t(done ? "start.done" : "start.open")}</Tag>;
  return (
    <Panel title={t("start.title")}>
      <p>{t("start.help")}</p>
      <ul className="grid gap-2">
        <li className="flex flex-wrap items-center gap-2">
          {mark(start.nda_signed)} {t("start.nda")}
        </li>
        <li className="flex flex-wrap items-center gap-2">
          {mark(start.order !== null)} {start.order ? t("start.orderIs", { order: start.order.reference, quote: start.order.quotation }) : t("start.order")}
        </li>
      </ul>
      {!start.order && project.state === "active" && can("project.manage") && <LinkOrder project={project} />}
      {start.may_waive && <Waive project={project} />}
    </Panel>
  );
}
