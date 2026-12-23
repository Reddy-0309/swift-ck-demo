import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useMe, useSession } from "@/app/session";
import { Button, Check, ErrorNotice, Notice, Page, Panel, SelectField, TextField } from "@/design/ui";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues, ticked } from "@/lib/forms";
import { contrastWithWhite, readableShade, roleName } from "@/lib/format";
import { LANGUAGES, useI18n } from "@/lib/i18n";

export function Component() {
  const { t } = useI18n();
  const { org, can } = useMe();
  const { reload } = useSession();
  const full = can("org.manage");
  const [colour, setColour] = useState(org.brand_colour);
  const ratio = contrastWithWhite(colour);
  const shade = ratio < 4.5 ? readableShade(colour) : "";
  const save = useMutation({
    mutationFn: async (body: Schemas["OrgChange"]) => {
      await unwrap(client.PATCH("/api/org", { body }));
      await reload();
    },
  });
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body: Schemas["OrgChange"] = { row_version: org.row_version, brand_colour: colour };
    if (full) {
      body.name = v.name ?? org.name;
      body.timezone = v.timezone ?? org.timezone;
      body.default_language = v.language ?? org.default_language;
      body.mfa_roles = ticked(e.currentTarget, "mfa_roles");
      body.single_session = v.single_session === "on";
    }
    save.mutate(body);
  };
  return (
    <Page title={t("settings.title", { name: org.name })}>
      <Panel>
        <ErrorNotice error={save.error} />
        {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
        <form className="grid max-w-xl gap-5" onSubmit={submit}>
          {full && <TextField name="name" label={t("orgs.name")} defaultValue={org.name} maxLength={200} required />}
          <div className="grid gap-2">
            <TextField
              label={t("settings.colour")}
              hint={t("settings.colourHint")}
              value={colour}
              pattern="#[0-9a-fA-F]{6}"
              maxLength={7}
              onChange={(e) => setColour(e.target.value)}
              error={ratio < 4.5 ? t("settings.contrast", { ratio: ratio.toFixed(1) }) : undefined}
              required
            />
            {shade && (
              <div>
                <Button onClick={() => setColour(shade)}>{t("settings.useShade", { colour: shade })}</Button>
              </div>
            )}
            {ratio >= 4.5 && (
              <div className="flex items-center gap-3">
                <span aria-hidden className="rounded-md px-4 py-2 font-semibold text-white" style={{ background: colour }}>
                  {org.name}
                </span>
                <span className="text-sm text-muted">{t("settings.contrast", { ratio: ratio.toFixed(1) })}</span>
              </div>
            )}
          </div>
          {full && (
            <>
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
            </>
          )}
          <div>
            <Button type="submit" kind="primary" busy={save.isPending} disabled={ratio < 4.5}>
              {t("app.save")}
            </Button>
          </div>
        </form>
      </Panel>
    </Page>
  );
}
