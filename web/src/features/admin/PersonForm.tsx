import type { SubmitEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Check, SelectField, TextField } from "@/design/ui";
import { ApiError, type Person } from "@/lib/api";
import { formValues, ticked } from "@/lib/forms";
import { roleName } from "@/lib/format";
import { LANGUAGES, useI18n } from "@/lib/i18n";

/** D-02: only Swift administrators give these, so a client cannot approve its own safety content. */
const APPROVAL_ROLES = ["sme", "bilingual_reviewer", "hazard_reviewer"];

export interface PersonValues {
  login_id: string;
  display_name: string;
  email: string | null;
  language: string;
  work_role: string | null;
  department: string | null;
  location: string | null;
  is_minor: boolean;
  roles: string[];
  review_languages: string[];
}

interface Props {
  person?: Person;
  error: unknown;
  busy: boolean;
  onSave: (values: PersonValues) => void;
}

export function PersonForm({ person, error, busy, onSave }: Props) {
  const { t } = useI18n();
  const { me, org, can } = useMe();
  const wrong = error instanceof ApiError ? error.fields : [];
  const check = (field: string) => (wrong.includes(field) ? t("error.invalid") : undefined);
  const own = person?.id === me.id;
  // Shown but not editable, so an administrator can see why a role is out of reach.
  const locked = (role: string) => own || (APPROVAL_ROLES.includes(role) && !can("org.manage"));

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const v = formValues(form);
    const orNull = (value: string | undefined) => value?.trim() ?? null;
    const kept = person?.roles.filter(locked) ?? [];
    onSave({
      login_id: v.login_id ?? person?.login_id ?? "",
      display_name: v.display_name ?? "",
      email: orNull(v.email) || null,
      language: v.language ?? "en",
      work_role: orNull(v.work_role) || null,
      department: orNull(v.department) || null,
      location: orNull(v.location) || null,
      is_minor: v.is_minor === "on",
      roles: [...new Set([...kept, ...ticked(form, "roles")])].sort(),
      review_languages: ticked(form, "review_languages"),
    });
  };

  return (
    <form className="grid gap-4" onSubmit={submit}>
      <TextField name="display_name" label={t("people.name")} defaultValue={person?.display_name} error={check("display_name")} maxLength={120} required />
      {!person && (
        <TextField name="login_id" label={t("people.login")} hint={t("people.loginHint")} error={check("login_id")} autoCapitalize="none" maxLength={120} required />
      )}
      <TextField name="email" type="email" label={t("people.email")} hint={person ? undefined : t("people.emailHint")} defaultValue={person?.email ?? ""} error={check("email")} />
      <SelectField name="language" label={t("people.language")} defaultValue={person?.language ?? org.default_language}>
        {Object.entries(LANGUAGES).map(([code, name]) => (
          <option key={code} value={code} lang={code}>
            {name}
          </option>
        ))}
      </SelectField>
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField name="work_role" label={t("people.workRole")} defaultValue={person?.work_role ?? ""} />
        <TextField name="department" label={t("people.department")} defaultValue={person?.department ?? ""} />
        <TextField name="location" label={t("people.location")} defaultValue={person?.location ?? ""} />
      </div>
      <fieldset>
        <legend className="font-semibold">{t("people.roles")}</legend>
        <div className="grid sm:grid-cols-2">
          {org.available_roles.map((role) => (
            <Check
              key={role}
              name="roles"
              value={role}
              label={roleName(role)}
              defaultChecked={person ? person.roles.includes(role) : role === "worker"}
              disabled={locked(role)}
            />
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="font-semibold">{t("people.reviews")}</legend>
        <div className="grid grid-cols-2 sm:grid-cols-3">
          {Object.entries(LANGUAGES).map(([code, name]) => (
            <Check
              key={code}
              name="review_languages"
              value={code}
              label={<span lang={code}>{name}</span>}
              defaultChecked={person?.review_languages?.includes(code) ?? false}
            />
          ))}
        </div>
      </fieldset>
      {!own && org.available_roles.includes("worker") && <Check name="is_minor" label={t("people.minor")} hint={t("people.minorHint")} defaultChecked={person?.is_minor} />}
      <div>
        <Button type="submit" kind="primary" busy={busy}>
          {t(person ? "app.save" : "people.add")}
        </Button>
      </div>
    </form>
  );
}
