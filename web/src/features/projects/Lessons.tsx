import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Button, Check, Dialog, ErrorNotice, Loading, Panel, Tag, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { day } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";

type Lesson = Schemas["LessonOut"];

function Words({ of }: { of: Lesson }) {
  const { t } = useI18n();
  return (
    <dl className="grid max-w-prose gap-2">
      {(["happened", "advice"] as const).map((k) => (
        <div key={k}>
          <dt className="text-sm text-muted">{t(`lessons.${k}`)}</dt>
          <dd className="whitespace-pre-line break-words">{of[k]}</dd>
        </div>
      ))}
    </dl>
  );
}

function LessonDialog({ projectId, of, onClose }: { projectId: string; of: Lesson | null; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = { title: v["title"] ?? "", happened: v["happened"] ?? "", advice: v["advice"] ?? "" };
    if (save.isPending) return;
    save.mutate(() =>
      of
        ? unwrap(client.PUT("/api/lessons/{lesson_id}", { params: { path: { lesson_id: of.id } }, body: { ...body, row_version: of.row_version } }))
        : unwrap(client.POST("/api/projects/{project_id}/lessons", { params: { path: { project_id: projectId } }, body })),
    );
  };
  return (
    <Dialog title={of ? t("lessons.changeNamed", { name: of.title }) : t("lessons.add")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        <TextField name="title" label={t("lessons.title")} defaultValue={of?.title} required maxLength={200} />
        <TextArea name="happened" label={t("lessons.happened")} defaultValue={of?.happened} required rows={3} maxLength={5000} />
        <TextArea name="advice" label={t("lessons.advice")} defaultValue={of?.advice} required rows={3} maxLength={5000} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t(of ? "app.save" : "lessons.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function ShareDialog({ of, onClose }: { of: Lesson; onClose: () => void }) {
  const { t } = useI18n();
  const share = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = { nothing_of_the_client: true as const, row_version: of.row_version };
    if (!share.isPending) share.mutate(() => unwrap(client.POST("/api/lessons/{lesson_id}/share", { params: { path: { lesson_id: of.id } }, body })));
  };
  return (
    <Dialog title={of.title} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={share.error} />
        <p>{t("lessons.shareHelp")}</p>
        <Words of={of} />
        <Check label={t("lessons.nothing")} required />
        <div>
          <Button type="submit" kind="primary" busy={share.isPending}>
            {t("lessons.shareDo")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Lessons({ projectId }: { projectId: string }) {
  const { t } = useI18n();
  const key = useKeys();
  const [open, setOpen] = useState<{ kind: "write" | "share"; of: Lesson | null } | null>(null);
  const drop = useChange<unknown>();
  const list = useQuery({
    queryKey: key("projects", projectId, "lessons"),
    queryFn: ({ signal }) => unwrap(client.GET("/api/projects/{project_id}/lessons", { params: { path: { project_id: projectId } }, signal })),
  });
  return (
    <Panel title={t("projects.lessons")}>
      <p className="max-w-prose">{t("lessons.help")}</p>
      <div>
        <Button kind="primary" onClick={() => setOpen({ kind: "write", of: null })}>
          {t("lessons.add")}
        </Button>
      </div>
      <ErrorNotice error={drop.error} />
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("lessons.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((x) => (
          <li key={x.id} className="grid gap-2 py-4">
            <div className="flex flex-wrap items-center gap-x-3">
              <h3 className="font-semibold">{x.title}</h3>
              {x.shared_at && <Tag kind="strong">{t("lessons.copied")}</Tag>}
            </div>
            <Words of={x} />
            <p className="text-sm text-muted">{t("lessons.by", { by: x.by ?? t("messages.somebody"), day: day(x.created_at, "en") })}</p>
            <div className="flex flex-wrap gap-2">
              {x.may_change && (
                <>
                  <Button aria-label={t("lessons.changeNamed", { name: x.title })} onClick={() => setOpen({ kind: "write", of: x })}>
                    {t("lessons.change")}
                  </Button>
                  <Button
                    aria-label={t("lessons.removeNamed", { name: x.title })}
                    onClick={() => {
                      if (confirm(t("lessons.removeSure", { name: x.title }))) {
                        drop.mutate(() => unwrap(client.DELETE("/api/lessons/{lesson_id}", { params: { path: { lesson_id: x.id }, query: { row_version: x.row_version } } })));
                      }
                    }}
                  >
                    {t("lessons.remove")}
                  </Button>
                </>
              )}
              {x.may_share && (
                <Button aria-label={t("lessons.shareNamed", { name: x.title })} onClick={() => setOpen({ kind: "share", of: x })}>
                  {t("lessons.share")}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {open?.kind === "write" && <LessonDialog projectId={projectId} of={open.of} onClose={() => setOpen(null)} />}
      {open?.kind === "share" && open.of && <ShareDialog of={open.of} onClose={() => setOpen(null)} />}
    </Panel>
  );
}
