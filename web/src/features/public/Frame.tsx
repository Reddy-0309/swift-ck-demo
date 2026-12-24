import { useEffect, type ReactNode } from "react";
import { SelectField } from "@/design/ui";
import { isLanguage, LANGUAGES, useI18n } from "@/lib/i18n";

/** For pages that people reach from outside, without signing in. ``owner`` says whose page it is. */
export function PublicFrame({ title, owner, children }: { title: string; owner?: string | undefined; children: ReactNode }) {
  const { t, language, setLanguage } = useI18n();
  useEffect(() => {
    document.title = `${title} | ${t("app.name")}`;
  }, [title, t]);
  return (
    <div className="min-h-dvh">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-2xl flex-wrap items-end justify-between gap-3 px-4 py-3">
          <p className="text-lg font-bold">
            <bdi>{owner ?? t("app.name")}</bdi>
          </p>
          <SelectField label={t("account.language")} value={language} onChange={(e) => isLanguage(e.target.value) && setLanguage(e.target.value)}>
            {Object.entries(LANGUAGES).map(([code, name]) => (
              <option key={code} value={code} lang={code}>
                {name}
              </option>
            ))}
          </SelectField>
        </div>
      </header>
      <main className="mx-auto grid max-w-2xl gap-5 px-4 py-6">
        <h1>{title}</h1>
        {children}
      </main>
    </div>
  );
}
