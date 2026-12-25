import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Button, Dialog, ErrorNotice, Loading, Panel, SelectField, TextArea, TextField } from "@/design/ui";
import { useKeys, useRefresh } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Facts } from "./Paper";

type Profile = Schemas["ProfileOut"];

function useStates() {
  return useQuery({ queryKey: ["states"], queryFn: ({ signal }) => unwrap(client.GET("/api/billing/states", { signal })), staleTime: Infinity });
}

function Edit({ row, onClose }: { row: Profile | null; onClose: () => void }) {
  const { t } = useI18n();
  const refresh = useRefresh();
  const states = useStates();
  const save = useMutation({
    mutationFn: (body: Schemas["ProfileIn"]) => unwrap(client.PUT("/api/billing/profile", { body })),
    onSuccess: async () => {
      await refresh();
      onClose();
    },
  });
  return (
    <Dialog title={t("profile.title")} onClose={onClose}>
      {states.isPending && <Loading />}
      <ErrorNotice error={states.error} />
      {states.data && (
        <form
          className="grid gap-4"
          onSubmit={(e: SubmitEvent<HTMLFormElement>) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            save.mutate({
              legal_name: v["name"] ?? "",
              address: v["address"] ?? "",
              gstin: v["gstin"]?.trim() || null,
              state: v["state"] ?? "",
              row_version: row?.row_version ?? 0,
            });
          }}
        >
          <TextField name="name" label={t("profile.name")} defaultValue={row?.legal_name} maxLength={200} required />
          <TextArea name="address" label={t("profile.address")} defaultValue={row?.address} minLength={5} maxLength={500} required />
          <TextField name="gstin" label={t("profile.gstin")} hint={t("profile.gstinHint")} defaultValue={row?.gstin ?? ""} maxLength={15} dir="ltr" autoComplete="off" />
          <SelectField name="state" label={t("profile.state")} hint={t("profile.stateHint")} defaultValue={row?.state ?? ""} required>
            <option value="">{t("profile.choose")}</option>
            {states.data.map((x) => (
              <option key={x.code} value={x.code}>
                {`${x.name} (${x.code})`}
              </option>
            ))}
          </SelectField>
          <ErrorNotice error={save.error} />
          <div>
            <Button type="submit" kind="primary" busy={save.isPending}>
              {t("profile.save")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

export function Profile() {
  const { t } = useI18n();
  const key = useKeys();
  const [open, setOpen] = useState(false);
  const states = useStates();
  const found = useQuery({
    queryKey: key("billing-profile"),
    // The library keeps no "undefined", and an empty answer is fine here.
    queryFn: async ({ signal }) => (await unwrap(client.GET("/api/billing/profile", { signal }))) ?? null,
  });
  const row = found.data;
  return (
    <Panel title={t("profile.title")}>
      {found.error && <ErrorNotice error={found.error} onRetry={() => void found.refetch()} />}
      {found.isPending && <Loading />}
      {row === null && <p>{t("profile.none")}</p>}
      {row && (
        <Facts
          rows={[
            [t("profile.name"), row.legal_name],
            [t("profile.address"), row.address],
            [t("profile.gstin"), <bdi key="g">{row.gstin ?? t("paper.unregistered")}</bdi>],
            [t("profile.state"), states.data?.find((x) => x.code === row.state)?.name ?? row.state],
          ]}
        />
      )}
      {row !== undefined && (
        <div>
          <Button onClick={() => setOpen(true)}>{t("profile.edit")}</Button>
        </div>
      )}
      {open && row !== undefined && <Edit row={row} onClose={() => setOpen(false)} />}
    </Panel>
  );
}
