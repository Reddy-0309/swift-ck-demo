import { useEffect, type ReactNode } from "react";
import { LANGUAGES, useI18n, type Language } from "@/lib/i18n";

/**
 * The first thing a worker needs is their own language, so it is the largest thing here.
 * Each name is in its own script and does not depend on the current interface language.
 */
export function AuthFrame({ title, children }: { title: string; children: ReactNode }) {
  const { t, language, setLanguage } = useI18n();
  useEffect(() => {
    document.title = `${title} | ${t("app.name")}`;
  }, [title, t]);
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <section aria-label={t("language.choose")} className="bg-brand p-4 text-white sm:p-6 lg:flex lg:flex-col lg:justify-center lg:p-12">
        <p className="mb-3 font-semibold lg:mb-8">{t("app.name")}</p>
        <ul className="grid grid-cols-3 gap-1 sm:gap-2">
          {(Object.keys(LANGUAGES) as Language[]).map((code) => (
            <li key={code}>
              <button
                type="button"
                lang={code}
                aria-pressed={code === language}
                onClick={() => setLanguage(code)}
                className={`min-h-12 w-full rounded-md border-2 px-1 py-1 text-base font-semibold sm:text-xl lg:min-h-20 lg:text-2xl ${
                  code === language ? "border-white bg-white text-brand" : "border-transparent hover:border-white"
                } focus-visible:outline-white`}
              >
                {LANGUAGES[code]}
              </button>
            </li>
          ))}
        </ul>
      </section>
      <main className="flex items-start justify-center px-4 py-8 lg:items-center">
        <div className="grid w-full max-w-md gap-5">
          <h1>{title}</h1>
          {children}
        </div>
      </main>
    </div>
  );
}
