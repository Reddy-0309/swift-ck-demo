import { useEffect, type ReactNode } from "react";
import { useLook } from "@/app/look";
import { Loading, TextField } from "@/design/ui";
import { In } from "@/features/knowledge/parts";
import { LANGUAGES, useI18n, type Language } from "@/lib/i18n";
import { usePortalHere, usePortalWords, type Portal } from "./portal";

/**
 * The first thing a worker needs is their own language, so it is the largest thing here.
 * Each name is in its own script and does not depend on the current interface language.
 */
export function AuthFrame({ title, portal, children }: { title: string; portal?: Portal | undefined; children: ReactNode }) {
  const { t, language, setLanguage } = useI18n();
  const here = usePortalHere();
  const look = portal ?? here.portal;
  const words = usePortalWords(look);
  const [heading, welcome, help] = [words("heading"), words("welcome"), words("help")];
  const name = look?.name ?? t("app.name");
  useLook(look?.brand_colour, look?.accent_colour);
  useEffect(() => {
    document.title = `${title} | ${name}`;
  }, [title, name]);
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="bg-brand p-4 text-white sm:p-6 lg:flex lg:flex-col lg:justify-center lg:p-12">
        <header className="mb-3 grid justify-items-start gap-2 lg:mb-8">
          {look?.logo_url && <img src={look.logo_url} alt="" className="h-12 max-w-60 rounded-md bg-white object-contain p-1 lg:h-16" />}
          <p className="font-semibold">
            <bdi>{name}</bdi>
          </p>
          {heading && (
            <p className="text-xl font-bold lg:text-3xl lg:leading-normal">
              <In language={heading.language}>{heading.text}</In>
            </p>
          )}
          {welcome && (
            <p className="max-w-prose whitespace-pre-line">
              <In language={welcome.language}>{welcome.text}</In>
            </p>
          )}
        </header>
        <section aria-label={t("language.choose")}>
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
      </div>
      <main className="flex items-start justify-center px-4 py-8 lg:items-center">
        <div className="grid w-full max-w-md gap-5">
          <h1>{title}</h1>
          {/* Until the address says whose it is, nobody knows which fields to show. */}
          {here.isLoading ? <Loading /> : children}
          {help && (
            <p className="border-t border-line pt-4 whitespace-pre-line text-muted">
              <In language={help.language}>{help.text}</In>
            </p>
          )}
        </div>
      </main>
    </div>
  );
}

/** At a client's own address nobody has to know a code. */
export function OrgField({ onType }: { onType?: (typed: string) => void }) {
  const { t } = useI18n();
  const { org } = usePortalHere();
  if (org) return <input type="hidden" name="org" value={org} />;
  return (
    <TextField
      name="org"
      label={t("signin.org")}
      hint={t("signin.orgHint")}
      autoComplete="organization"
      autoCapitalize="none"
      spellCheck={false}
      dir="ltr"
      required
      onChange={(e) => onType?.(e.target.value)}
    />
  );
}
