import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Dialog, ErrorNotice, Loading, Panel } from "@/design/ui";
import { client, HOME, unwrap } from "@/lib/api";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { Complaint, Receipt, TopicAndText, topicOf } from "./parts";

export function MyComplaints() {
  const { t } = useI18n();
  const queries = useQueryClient();
  const again = () => queries.invalidateQueries({ queryKey: ["my-complaints"] });
  const [open, setOpen] = useState(false);
  const list = useQuery({ queryKey: ["my-complaints"], queryFn: ({ signal }) => unwrap(client.GET("/api/me/complaints", { ...HOME, signal })) });
  const send = useMutation({
    mutationFn: (v: Record<string, string | undefined>) =>
      unwrap(client.POST("/api/me/complaints", { body: { topic: topicOf(v.topic), text: v.text ?? "" }, ...HOME })),
    onSuccess: again,
  });
  const reply = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) =>
      unwrap(client.POST("/api/me/complaints/{complaint_id}/reply", { params: { path: { complaint_id: id } }, body: { text }, ...HOME })),
    onSuccess: again,
  });
  const close = () => {
    setOpen(false);
    send.reset();
  };
  return (
    <Panel title={t("complaint.title")}>
      <p>{t("complaint.help")}</p>
      <div>
        <Button onClick={() => setOpen(true)}>{t("complaint.new")}</Button>
      </div>
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data && list.data.length > 0 && (
        <ul className="divide-y divide-line">
          {list.data.map((c) => (
            <li key={c.id} className="py-4">
              <Complaint
                complaint={c}
                busy={reply.isPending && reply.variables.id === c.id}
                error={reply.variables?.id === c.id ? reply.error : null}
                onReply={(text) => reply.mutate({ id: c.id, text })}
              />
            </li>
          ))}
        </ul>
      )}
      {open && (
        <Dialog title={t("complaint.new")} onClose={close}>
          {send.data ? (
            <div className="grid gap-4">
              <Receipt filed={send.data} />
              <div>
                <Button kind="primary" onClick={close}>
                  {t("complaint.done")}
                </Button>
              </div>
            </div>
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
              <div>
                <Button type="submit" kind="primary" busy={send.isPending}>
                  {t("complaint.send")}
                </Button>
              </div>
            </form>
          )}
        </Dialog>
      )}
    </Panel>
  );
}
