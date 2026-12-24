import { useState } from "react";
import { Link } from "react-router";
import { useMe } from "@/app/session";
import { Button, ErrorNotice, Loading, Page, Panel, Table, Tag } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import { period } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSessions } from "./data";
import { PlanDialog } from "./PlanDialog";

export function Component() {
  const { t, language } = useI18n();
  const { can, org } = useMe();
  const view = useView(["coming", "past"]);
  const list = useSessions(view === "past");
  const [open, setOpen] = useState(false);
  return (
    <Page
      title={t("nav.sessions")}
      actions={
        can("session.manage") && (
          <Button kind="primary" onClick={() => setOpen(true)}>
            {t("training.plan")}
          </Button>
        )
      }
    >
      <Views label={t("nav.sessions")} views={[["coming", "training.coming"], ["past", "training.past"]]} now={view} />
      {open && <PlanDialog session={null} onClose={() => setOpen(false)} />}
      <Panel>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <p>{t(view === "past" ? "training.nonePast" : "training.none")}</p>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("nav.sessions")}
            rowKey={(s) => s.id}
            rows={list.data}
            columns={[
              {
                label: t("courses.name"),
                cell: (s) => (
                  <>
                    <Link to={`/sessions/${s.id}`} className="inline-flex min-h-11 items-center font-semibold">
                      {s.title}
                    </Link>{" "}
                    {s.cancelled && <Tag kind="bad">{t("sessions.cancelled")}</Tag>}
                    <span lang={s.language} className="block text-muted">
                      {s.course}
                    </span>
                  </>
                ),
              },
              { label: t("training.starts"), cell: (s) => period(s.starts_at, s.ends_at, org.timezone, language) },
              { label: t("training.place"), cell: (s) => s.place || t("sessions.online") },
              { label: t("training.instructor"), cell: (s) => s.instructor ?? t("training.nobody") },
              {
                label: t("training.capacity"),
                cell: (s) => (
                  <>
                    {t("training.seats", { booked: s.booked, capacity: s.capacity })}
                    {s.waiting > 0 && <span className="block">{t("training.waiting", { n: s.waiting })}</span>}
                    {s.attended > 0 && <span className="block">{t("training.came", { n: s.attended })}</span>}
                  </>
                ),
              },
            ]}
          />
        )}
        <p className="text-sm text-muted">{t("training.zone", { zone: org.timezone })}</p>
      </Panel>
    </Page>
  );
}
