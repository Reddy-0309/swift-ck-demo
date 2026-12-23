import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useMe, useSession } from "@/app/session";
import { Button, ErrorNotice, Loading, Notice, Panel, TextArea, TextField } from "@/design/ui";
import { Secret } from "@/design/Secret";
import { useKeys } from "@/features/knowledge/data";
import { LanguageSelect } from "@/features/knowledge/parts";
import { client, unwrap, type Schemas } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { direction, useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import { ColourField, readable } from "./Colour";

const EMPTY = { heading: "", welcome: "", help: "" };

function LookForm({ now }: { now: Schemas["BrandingOut"] }) {
  const { t } = useI18n();
  const { org } = useMe();
  const { reload } = useSession();
  const queries = useQueryClient();
  const [brand, setBrand] = useState(now.brand_colour);
  // The service answers with the brand colour when there is no second one.
  const [accent, setAccent] = useState(now.accent_colour === now.brand_colour ? "" : now.accent_colour);
  const [logo, setLogo] = useState(now.logo_upload_id);
  const [words, setWords] = useState(now.words);
  const [language, setLanguage] = useState(now.default_language);
  const said = words[language] ?? EMPTY;
  const say = (part: Partial<typeof EMPTY>) => setWords({ ...words, [language]: { ...said, ...part } });
  const picture = useMutation({ mutationFn: (file: File) => upload("image", file), onSuccess: setLogo });
  const save = useMutation({
    mutationFn: async (sender_name: string) => {
      await unwrap(
        client.PUT("/api/branding", {
          body: { brand_colour: brand, accent_colour: accent || null, logo_upload_id: logo, sender_name, words, row_version: now.row_version },
        }),
      );
      await reload();
      await queries.invalidateQueries();
    },
  });
  const text = { lang: language, dir: direction(language) };
  return (
    <form
      className="grid gap-6"
      onSubmit={(e: SyntheticEvent<HTMLFormElement>) => {
        e.preventDefault();
        if (!save.isPending) save.mutate(formValues(e.currentTarget)["sender_name"] ?? "");
      }}
    >
      <Panel title={t("look.colours")}>
        <div className="grid items-start gap-6 lg:grid-cols-2">
          <ColourField label={t("settings.colour")} hint={t("settings.colourHint")} sample={org.name} value={brand} onChange={setBrand} />
          <ColourField optional label={t("look.accent")} hint={t("look.accentHint")} sample={org.name} value={accent} onChange={setAccent} />
        </div>
        <p className="text-muted">{t("look.safety")}</p>
      </Panel>
      <Panel title={t("look.logo")}>
        {logo && logo === now.logo_upload_id && now.logo_url && (
          <img src={now.logo_url} alt={t("look.logoNow")} className="h-16 max-w-60 rounded-md border border-line bg-white object-contain p-1 justify-self-start" />
        )}
        <TextField type="file"
          label={t("look.logo")}
          hint={t("look.logoHint")}
          accept=".png,.jpg,.jpeg,.webp"
          disabled={picture.isPending}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) picture.mutate(file);
          }}
        />
        {picture.isPending && <Loading />}
        <ErrorNotice error={picture.error} />
        {picture.isSuccess && <Notice kind="done">{t("look.logoReady")}</Notice>}
        {logo && (
          <div>
            <Button onClick={() => setLogo(null)}>{t("look.logoRemove")}</Button>
          </div>
        )}
      </Panel>
      <Panel title={t("look.words")}>
        <p className="max-w-prose">{t("look.wordsHelp")}</p>
        <div className="max-w-xs">
          <LanguageSelect label={t("courses.language")} value={language} onChange={(e) => setLanguage(e.target.value)} />
        </div>
        <TextField label={t("look.heading")} maxLength={80} value={said.heading ?? ""} onChange={(e) => say({ heading: e.target.value })} {...text} />
        <TextArea label={t("look.welcome")} maxLength={400} value={said.welcome ?? ""} onChange={(e) => say({ welcome: e.target.value })} {...text} />
        <TextField label={t("look.help")} maxLength={200} value={said.help ?? ""} onChange={(e) => say({ help: e.target.value })} {...text} />
      </Panel>
      <Panel title={t("look.mailAndAddress")}>
        <TextField name="sender_name" label={t("look.sender")} hint={t("look.senderHint", { address: now.sender_address })} maxLength={80} defaultValue={now.sender_name} />
        {now.portal_url && <Secret label={t("look.address")} value={now.portal_url} />}
      </Panel>
      <ErrorNotice error={save.error} />
      {save.isSuccess && <Notice kind="done">{t("app.saved")}</Notice>}
      <div>
        <Button type="submit" kind="primary" busy={save.isPending} disabled={picture.isPending || !readable(brand) || (accent !== "" && !readable(accent))}>
          {t("app.save")}
        </Button>
      </div>
    </form>
  );
}

export function Look() {
  const key = useKeys();
  const now = useQuery({ queryKey: key("branding"), staleTime: Infinity, queryFn: ({ signal }) => unwrap(client.GET("/api/branding", { signal })) });
  if (now.error) return <ErrorNotice error={now.error} onRetry={() => void now.refetch()} />;
  if (!now.data) return <Loading />;
  return <LookForm key={now.data.row_version} now={now.data} />;
}
