import { Printer } from "lucide-react";
import { Link, useParams } from "react-router";
import { QrCode } from "@/design/QrCode";
import { Button, ErrorNotice, Loading, Notice, Page } from "@/design/ui";
import { day } from "@/lib/format";
import { direction, isLanguage, translate, useI18n } from "@/lib/i18n";
import type { Key } from "@/locales/en";
import { useMyCertificates } from "./Awards";
import { CertificateState } from "./certificates";

export function Component() {
  const { t } = useI18n();
  const { certificateId = "" } = useParams();
  const list = useMyCertificates();
  const c = list.data?.find((x) => x.id === certificateId);
  // The paper is in the language of the course, whatever the screen around it is in.
  const language = c && isLanguage(c.language) ? c.language : "en";
  const words = (key: Key) => translate(language, key);
  return (
    <Page
      title={t("cert.title")}
      actions={
        <div className="flex flex-wrap gap-3">
          <Button onClick={() => print()} disabled={!c}>
            <Printer aria-hidden className="size-5" />
            {t("cert.print")}
          </Button>
          <Link to="/learn" className="btn">
            {t("learn.back")}
          </Link>
        </div>
      }
    >
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data && !c && <Notice kind="error">{t("error.not_found")}</Notice>}
      {c && (
        <article
          lang={language}
          dir={direction(language)}
          className="grid gap-8 rounded-lg border border-s-[1.25rem] border-line bg-white p-6 [print-color-adjust:exact] sm:p-12"
          style={{ borderInlineStartColor: c.brand_colour }}
        >
          <div className="flex flex-wrap items-start justify-between gap-4">
            <p className="text-xl font-bold">
              <bdi>{c.organisation}</bdi>
            </p>
            {c.state !== "valid" && <CertificateState state={c.state} large />}
          </div>
          <div className="grid gap-2">
            <h2>{words("cert.title")}</h2>
            <p className="text-3xl leading-normal font-bold sm:text-4xl sm:leading-normal">
              <bdi>{c.holder}</bdi>
            </p>
            <p className="text-lg">{words("cert.has")}</p>
            <p className="text-2xl leading-normal font-semibold">{c.title}</p>
          </div>
          <div className="flex flex-wrap items-end justify-between gap-6">
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1">
              <dt className="text-muted">{words("cert.issued")}</dt>
              <dd>{day(c.issued_at, language)}</dd>
              {c.expires_on && (
                <>
                  <dt className="text-muted">{words("cert.until")}</dt>
                  <dd>{day(c.expires_on, language)}</dd>
                </>
              )}
              <dt className="text-muted">{words("cert.number")}</dt>
              <dd>
                <bdi>{c.label}</bdi>
              </dd>
            </dl>
            <div className="grid max-w-44 justify-items-center gap-1 text-center text-sm">
              <QrCode text={c.verify_url} label={words("cert.scan")} className="size-32" />
              <a href={c.verify_url}>{words("cert.scan")}</a>
            </div>
          </div>
        </article>
      )}
    </Page>
  );
}
