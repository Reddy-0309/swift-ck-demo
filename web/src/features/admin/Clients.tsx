import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useNavigate } from "react-router";
import { useMe, useSession } from "@/app/session";
import { Button, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextField } from "@/design/ui";
import { client, HOME, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Item = Schemas["OrgListItem"];

function AddClient({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const queries = useQueryClient();
  const add = useMutation({
    mutationFn: (body: Schemas["OrgNew"]) => unwrap(client.POST("/api/orgs", { body, ...HOME })),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: ["orgs"] });
      onClose();
    },
  });
  return (
    <Dialog title={t("orgs.new")} onClose={onClose}>
      <form
        className="grid gap-4"
        onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          add.mutate({ id: v.id ?? "", name: v.name ?? "", region: "ap-south-1" });
        }}
      >
        <ErrorNotice error={add.error} />
        <TextField name="name" label={t("orgs.name")} maxLength={200} required />
        <TextField name="id" label={t("orgs.code")} hint={t("orgs.codeHint")} pattern="[a-z0-9][a-z0-9\-]{1,62}" autoCapitalize="none" required />
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("orgs.new")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function StaffAccess({ org, onClose }: { org: Item; onClose: () => void }) {
  const { t } = useI18n();
  const queries = useQueryClient();
  const people = useQuery({
    queryKey: ["swift-staff"],
    queryFn: () => unwrap(client.GET("/api/users", { params: { query: { status: "active", limit: 200 } }, ...HOME })),
  });
  const change = useMutation({
    mutationFn: ({ user, give }: { user: string; give: boolean }) => {
      const options = { params: { path: { org_id: org.id, user_id: user } }, ...HOME };
      const path = "/api/orgs/{org_id}/staff/{user_id}" as const;
      return unwrap(give ? client.PUT(path, options) : client.DELETE(path, options));
    },
    onSuccess: () => queries.invalidateQueries({ queryKey: ["orgs"] }),
  });
  const [user, setUser] = useState("");
  return (
    <Dialog title={t("orgs.staffFor", { name: org.name })} onClose={onClose}>
      <div className="grid gap-4">
        <ErrorNotice error={people.error ?? change.error} />
        {change.isSuccess && <Notice kind="done">{t(change.variables.give ? "orgs.given" : "orgs.removed")}</Notice>}
        <SelectField label={t("orgs.person")} value={user} onChange={(e) => setUser(e.target.value)}>
          <option value="" />
          {people.data?.items.map((p) => (
            <option key={p.id} value={p.id}>
              {p.display_name}
            </option>
          ))}
        </SelectField>
        <div className="flex flex-wrap gap-2">
          <Button kind="primary" disabled={!user} busy={change.isPending} onClick={() => change.mutate({ user, give: true })}>
            {t("orgs.give")}
          </Button>
          <Button disabled={!user} busy={change.isPending} onClick={() => change.mutate({ user, give: false })}>
            {t("orgs.remove")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const { enter } = useSession();
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const [staffOf, setStaffOf] = useState<Item | null>(null);
  const list = useQuery({ queryKey: ["orgs"], queryFn: () => unwrap(client.GET("/api/orgs", HOME)) });
  const open = useMutation({ mutationFn: enter, onSuccess: () => navigate("/") });
  const admin = can("org.manage");
  return (
    <Page
      title={t("orgs.title")}
      actions={
        admin && (
          <Button kind="primary" onClick={() => setAdding(true)}>
            {t("orgs.new")}
          </Button>
        )
      }
    >
      <Panel>
        <ErrorNotice error={open.error} />
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.length === 0 && <p>{t("orgs.none")}</p>}
        {list.data && list.data.length > 0 && (
          <Table
            caption={t("orgs.title")}
            rows={list.data}
            rowKey={(o) => o.id}
            columns={[
              { label: t("orgs.name"), cell: (o) => <bdi className="font-semibold">{o.name}</bdi> },
              { label: t("orgs.code"), cell: (o) => <bdi>{o.id}</bdi> },
              { label: t("orgs.region"), cell: (o) => <bdi>{o.region}</bdi> },
              {
                label: t("orgs.actions"),
                cell: (o) => (
                  <div className="flex flex-wrap gap-2">
                    {o.assigned && (
                      <Button
                        aria-label={`${t("orgs.open")} ${o.name}`}
                        busy={open.isPending && open.variables === o.id}
                        onClick={() => open.mutate(o.id)}
                      >
                        {t("orgs.open")}
                      </Button>
                    )}
                    {admin && (
                      <Button aria-label={`${t("orgs.staff")}: ${o.name}`} onClick={() => setStaffOf(o)}>
                        {t("orgs.staff")}
                      </Button>
                    )}
                  </div>
                ),
              },
            ]}
          />
        )}
      </Panel>
      {adding && <AddClient onClose={() => setAdding(false)} />}
      {staffOf && <StaffAccess org={staffOf} onClose={() => setStaffOf(null)} />}
    </Page>
  );
}
