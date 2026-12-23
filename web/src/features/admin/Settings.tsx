import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useMe, useSession } from "@/app/session";
import { Button, Check, ErrorNotice, Notice, Page, Panel, SelectField, TextField } from "@/design/ui";
import { useView, Views } from "@/features/courses/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues, ticked } from "@/lib/forms";
import { roleName } from "@/lib/format";
import { LANGUAGES, useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { ColourField, readable } from "./Colour";
import { Directory } from "./Directory";
import { Look } from "./Look";
import { LearningSystems } from "./LearningSystems";
import { Webhooks } from "./Webhooks";

function General() {
  const { t } = useI18n();
  const { org } = useMe();
  const { reload } = useSession();
  const [colour, setColour] = useState(org.brand_colour);
  const save = useMutation({
    mutationFn: async (body: Schemas["OrgChange"]) => {
      await unwrap(client.PATCH("/api/org", { body }));
      await reload();
    },
  });
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    save.mutate({
      row_version: org.row_version,
      brand_colour: colour,
      name: v.name ?? org.name,
      timezone: v.timezone ?? org.timezone,
      default_language: v.language ?? org.default_language,
      mfa_roles: ticked(e.currentTarget, "mfa_roles"),
      single_session: v.single_session === "on",
    });
  };
  return (
      <Panel title={t("settings.general")}>
        <ErrorNotice error={save.error} />
        {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
        <form className="grid max-w-xl gap-5" onSubmit={submit}>
          <TextField name="name" label={t("orgs.name")} defaultValue={org.name} maxLength={200} required />
          <ColourField label={t("settings.colour")} hint={t("settings.colourHint")} sample={org.name} value={colour} onChange={setColour} />
              <SelectField name="language" label={t("settings.language")} defaultValue={org.default_language}>
                {Object.entries(LANGUAGES).map(([code, name]) => (
                  <option key={code} value={code} lang={code}>
                    {name}
                  </option>
                ))}
              </SelectField>
              <SelectField name="timezone" label={t("settings.timezone")} defaultValue={org.timezone}>
                {[...new Set([org.timezone, ...Intl.supportedValuesOf("timeZone")])].sort().map((z) => (
                  <option key={z}>{z}</option>
                ))}
              </SelectField>
              <fieldset>
                <legend className="font-semibold">{t("settings.mfa")}</legend>
                <div className="grid sm:grid-cols-2">
                  {org.available_roles.map((r) => (
                    <Check key={r} name="mfa_roles" value={r} label={roleName(r)} defaultChecked={org.mfa_roles.includes(r)} />
                  ))}
                </div>
              </fieldset>
              <Check name="single_session" label={t("settings.single")} defaultChecked={org.single_session} />
          <div>
            <Button type="submit" kind="primary" busy={save.isPending} disabled={!readable(colour)}>
              {t("app.save")}
            </Button>
          </div>
        </form>
      </Panel>
  );
}

const VIEWS = ["general", "look", "directory", "lti", "webhooks"] as const;
const NEEDS = { general: "org.manage", look: "branding.manage", directory: "sso.manage", lti: "sso.manage", webhooks: "sso.manage" } as const;

export function Component() {
  const { t } = useI18n();
  const { org, can } = useMe();
  const wanted = useView(VIEWS);
  const mine = VIEWS.filter((v) => can(NEEDS[v]));
  const view = mine.find((v) => v === wanted) ?? mine[0];
  return (
    <Page title={t("settings.title", { name: org.name })}>
      {mine.length > 1 && <Views label={t("nav.settings")} views={mine.map((v): [string, Key] => [v, `settings.${v}`])} now={view ?? ""} />}
      {view === "general" && <General />}
      {view === "look" && <Look />}
      {view === "directory" && <Directory />}
      {view === "lti" && <LearningSystems />}
      {view === "webhooks" && <Webhooks />}
    </Page>
  );
}
