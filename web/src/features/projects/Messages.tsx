import { useInfiniteQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { Button, Check, ErrorNotice, Loading, Notice, Panel, Tag, TextArea } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Project } from "./data";

const MOST = 10;
const AUDIENCES = ["team", "client"] as const;
type Audience = (typeof AUDIENCES)[number];
/** Swift people choose who reads. Clients have routes of their own, which know only one kind. */
type Side = { side: "staff"; audience: Audience; crew: Project["crew"] } | { side: "client" };

function List({ projectId, of }: { projectId: string; of: Side }) {
  const { t } = useI18n();
  const key = useKeys();
  const audience = of.side === "staff" ? of.audience : "client";
  const list = useInfiniteQuery({
    queryKey: key("projects", projectId, "messages", of.side, audience),
    initialPageParam: null as string | null,
    queryFn: ({ signal, pageParam }) => {
      const before = pageParam ? { before: pageParam } : {};
      return of.side === "staff"
        ? unwrap(client.GET("/api/projects/{project_id}/messages", { params: { path: { project_id: projectId }, query: { audience, ...before } }, signal }))
        : unwrap(client.GET("/api/client/projects/{project_id}/messages", { params: { path: { project_id: projectId }, query: before }, signal }));
    },
    getNextPageParam: (page) => (page.more ? page.messages.at(-1)?.at : undefined),
  });
  if (list.error && !list.data) return <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  const messages = list.data.pages.flatMap((p) => p.messages);
  if (!messages.length) return <p>{t("messages.none")}</p>;
  return (
    <>
      <ErrorNotice error={list.error} />
      <ol className="divide-y divide-line">
        {messages.map((m) => (
          <li key={m.id} className="grid gap-1 py-3">
            <p className="flex flex-wrap items-center gap-x-3 text-sm">
              <span className="font-semibold">{m.by ?? t("messages.somebody")}</span>
              {m.from_client && <Tag>{t("messages.fromClient")}</Tag>}
              <span className="text-muted">{dateTime(m.at, "en")}</span>
            </p>
            <p className="max-w-prose whitespace-pre-line break-words">{m.text}</p>
            {m.told.length > 0 && <p className="text-sm text-muted">{t("messages.told", { names: m.told.join(", ") })}</p>}
          </li>
        ))}
      </ol>
      {list.hasNextPage && (
        <div>
          <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
            {t("messages.earlier")}
          </Button>
        </div>
      )}
    </>
  );
}

function Write({ projectId, of }: { projectId: string; of: Side }) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [tooMany, setTooMany] = useState(false);
  const [round, setRound] = useState(0);
  const send = useChange<unknown>(() => {
    setText("");
    setRound((n) => n + 1);
  });
  const words = of.side === "client" ? (["messages.writeSwift", "messages.sendSwift"] as const) : of.audience === "team" ? (["messages.write", "messages.send"] as const) : (["messages.writeClient", "messages.sendClient"] as const);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const tell = ticked(e.currentTarget, "tell");
    setTooMany(tell.length > MOST);
    if (tell.length > MOST || send.isPending) return;
    const path = { project_id: projectId };
    send.mutate(() =>
      of.side === "staff"
        ? unwrap(client.POST("/api/projects/{project_id}/messages", { params: { path }, body: { audience: of.audience, text, tell } }))
        : unwrap(client.POST("/api/client/projects/{project_id}/messages", { params: { path }, body: { text } })),
    );
  };
  return (
    <form className="grid max-w-prose gap-4" onSubmit={submit}>
      <ErrorNotice error={send.error} />
      {tooMany && <Notice kind="error">{t("messages.tooMany")}</Notice>}
      <TextArea label={t(words[0])} hint={t("messages.never")} value={text} required maxLength={5000} rows={3} onChange={(e) => setText(e.target.value)} />
      {of.side === "staff" && of.audience === "team" && of.crew.length > 0 && (
        <details key={round}>
          <summary className="min-h-11 cursor-pointer py-2 font-semibold">{t("messages.tell")}</summary>
          <fieldset>
            <legend className="text-sm text-muted">{t("messages.tellHelp")}</legend>
            {of.crew.map((c) => (
              <Check key={c.ref} name="tell" value={c.ref} label={c.name} />
            ))}
          </fieldset>
        </details>
      )}
      <div>
        <Button type="submit" kind="primary" busy={send.isPending}>
          {t(words[1])}
        </Button>
      </div>
    </form>
  );
}

export function Messages({ project }: { project: Project }) {
  const { t } = useI18n();
  const [params] = useSearchParams();
  const audience = AUDIENCES.find((a) => a === params.get("audience")) ?? "team";
  const of = { side: "staff", audience, crew: project.crew } as const;
  return (
    <Panel title={t("projects.messages")}>
      <nav aria-label={t("messages.who")}>
        <ul className="flex flex-wrap gap-2">
          {AUDIENCES.map((a) => (
            <li key={a}>
              <Link
                to={`?view=messages&audience=${a}`}
                aria-current={a === audience ? "page" : undefined}
                className={`flex min-h-11 items-center border-b-4 px-2 font-semibold ${a === audience ? "border-accent text-ink" : "border-transparent text-muted"}`}
              >
                {t(`messages.${a}`)}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <Notice>{t(`messages.${audience}Help`)}</Notice>
      <Write key={audience} projectId={project.id} of={of} />
      <List projectId={project.id} of={of} />
    </Panel>
  );
}

export function ClientMessages({ projectId }: { projectId: string }) {
  const { t } = useI18n();
  const of = { side: "client" } as const;
  return (
    <Panel title={t("projects.messages")}>
      <Write projectId={projectId} of={of} />
      <List projectId={projectId} of={of} />
    </Panel>
  );
}
