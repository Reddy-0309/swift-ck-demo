import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNotice, Panel, TextField } from "@/design/ui";
import { usePortalHere } from "@/features/auth/portal";
import { PublicFrame } from "@/features/public/Frame";
import { client, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Complaint, Receipt, TopicAndText, topicOf } from "./parts";

function Org({ fixed }: { fixed: string | null | undefined }) {
  const { t } = useI18n();
  if (fixed) return <input type="hidden" name="org" value={fixed} />;
  return <TextField name="org" label={t("complaint.org")} autoCapitalize="none" spellCheck={false} dir="ltr" maxLength={63} />;
}

/** Nobody needs an account here, and the page never says whether a person is known. */
export function Component() {
  const { t, language } = useI18n();
  const here = usePortalHere();
  const org = here.org ?? "";
  const officer = useQuery({
    queryKey: ["officer", org],
    enabled: !here.isLoading,
    queryFn: ({ signal }) => unwrap(client.GET("/api/complaints/officer", { params: { query: { org } }, signal })),
  });
  const send = useMutation({
    mutationFn: (v: Record<string, string | undefined>) =>
      unwrap(
        client.POST("/api/complaints", {
          body: { org: v.org ?? "", topic: topicOf(v.topic), text: v.text ?? "", name: v.name ?? "", email: v.email?.trim() ? v.email : null, language },
        }),
      ),
  });
  const [key, setKey] = useState({ org: "", code: "" });
  const look = useMutation({
    mutationFn: (body: { org: string; code: string }) => unwrap(client.POST("/api/complaints/status", { body })),
  });
  const reply = useMutation({
    mutationFn: (text: string) => unwrap(client.POST("/api/complaints/reply", { body: { ...key, text } })),
  });
  const shown = reply.data ?? look.data;
  return (
    <PublicFrame title={t("complaint.title")} owner={here.portal?.name}>
      <Panel title={t("complaint.new")}>
        <p>{t("complaint.help")}</p>
        {officer.data?.name && <p>{t("complaint.officer", { name: officer.data.name })}</p>}
        {send.data ? (
          <Receipt filed={send.data} />
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              send.mutate(formValues(e.currentTarget));
            }}
          >
            <ErrorNotice error={send.error} />
            <TopicAndText />
            <Org fixed={here.org} />
            <TextField name="name" label={t("complaint.name")} autoComplete="name" maxLength={120} />
            <TextField name="email" type="email" label={t("complaint.email")} hint={t("complaint.emailHint")} autoComplete="email" dir="ltr" />
            <div>
              <Button type="submit" kind="primary" busy={send.isPending}>
                {t("complaint.send")}
              </Button>
            </div>
          </form>
        )}
      </Panel>
      <Panel title={t("complaint.check")}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            const v = formValues(e.currentTarget);
            const body = { org: v.org ?? "", code: v.code ?? "" };
            setKey(body);
            reply.reset();
            look.mutate(body);
          }}
        >
          <ErrorNotice error={look.error} />
          <TextField name="code" label={t("complaint.code")} autoComplete="off" autoCapitalize="characters" spellCheck={false} dir="ltr" minLength={10} maxLength={40} required />
          <Org fixed={here.org} />
          <div>
            <Button type="submit" busy={look.isPending}>
              {t("complaint.open")}
            </Button>
          </div>
        </form>
        {shown && <Complaint complaint={shown} busy={reply.isPending} error={reply.error} onReply={(text) => reply.mutate(text)} />}
      </Panel>
    </PublicFrame>
  );
}
