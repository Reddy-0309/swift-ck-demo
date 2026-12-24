import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextArea, TextField } from "@/design/ui";
import { useChange, useKeys } from "@/features/knowledge/data";
import { In, LanguageName, LanguageSelect, StateTag } from "@/features/knowledge/parts";
import { PackageView } from "@/features/learn/PackageFrame";
import { VideoView } from "@/features/learn/VideoPlayer";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { clock, day } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import { upload } from "@/lib/upload";
import type { Key } from "@/locales/en";
import { useBanks, useCourses, useCourseware, useVideos } from "./data";
import { useView, Views } from "./parts";

export const TRACKS = ["general", "onboarding", "compliance", "sales", "university"] as const;

function NewCourse({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const make = useChange<Schemas["CourseOut"]>((course) => void navigate(`/courses/${course.id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = {
      code: v["code"] ?? "",
      title: v["title"] ?? "",
      language: v["language"] ?? "en",
      track: TRACKS.find((x) => x === v["track"]) ?? ("general" as const),
    };
    if (!make.isPending) make.mutate(() => unwrap(client.POST("/api/courses", { body })));
  };
  return (
    <Dialog title={t("courses.new")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={make.error} />
        <TextField name="title" label={t("courses.name")} required maxLength={200} />
        <TextField name="code" label={t("courses.code")} hint={t("courses.codeHint")} required maxLength={64} dir="ltr" />
        <LanguageSelect name="language" label={t("courses.language")} defaultValue="en" />
        <SelectField name="track" label={t("courses.track")} hint={t("courses.trackHint")} defaultValue="general">
          {TRACKS.map((x) => (
            <option key={x} value={x}>
              {t(`track.${x}`)}
            </option>
          ))}
        </SelectField>
        <div>
          <Button type="submit" kind="primary" busy={make.isPending}>
            {t("courses.create")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function CourseList() {
  const { t } = useI18n();
  const { can } = useMe();
  const list = useCourses();
  const [adding, setAdding] = useState(false);
  return (
    <Panel title={t("nav.courses")}>
      <div>
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("courses.new")}
        </Button>
      </div>
      {adding && <NewCourse onClose={() => setAdding(false)} />}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("courses.none")}</p>}
      {list.data && list.data.length > 0 && (
        <Table
          caption={t("nav.courses")}
          rows={list.data}
          rowKey={(c) => c.id}
          columns={[
            {
              label: t("courses.name"),
              cell: (c) => (
                <Link to={`/courses/${c.id}`} className="inline-flex min-h-11 items-center">
                  <In language={c.language}>{c.title}</In>
                </Link>
              ),
            },
            { label: t("courses.code"), cell: (c) => <bdi>{c.code}</bdi> },
            { label: t("courses.track"), cell: (c) => t(`track.${c.track}`) },
            {
              label: t("courses.state"),
              cell: (c) => (c.archived ? t("courses.archived") : c.published ? t(c.has_draft ? "courses.liveAndDraft" : "courses.live", { n: c.published }) : t("courses.draftOnly")),
            },
            {
              label: t("courses.people"),
              cell: (c) => {
                const text = t("courses.finishedOf", { done: c.finished, all: c.people });
                return can("enrolment.manage") ? <Link to={`/courses/${c.id}/people`}>{text}</Link> : text;
              },
            },
          ]}
        />
      )}
    </Panel>
  );
}

function Banks() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const list = useBanks();
  const [adding, setAdding] = useState(false);
  const make = useChange<Schemas["BankOut"]>((bank) => void navigate(`/courses/questions/${bank.id}`));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    if (!make.isPending) make.mutate(() => unwrap(client.POST("/api/question-banks", { body: { title: v["title"] ?? "", language: v["language"] ?? "en" } })));
  };
  return (
    <Panel title={t("courses.questions")}>
      <p className="max-w-prose">{t("banks.help")}</p>
      <div>
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("banks.new")}
        </Button>
      </div>
      {adding && (
        <Dialog title={t("banks.new")} onClose={() => setAdding(false)}>
          <form className="grid gap-4" onSubmit={submit}>
            <ErrorNotice error={make.error} />
            <TextField name="title" label={t("courses.name")} required maxLength={200} />
            <LanguageSelect name="language" label={t("courses.language")} defaultValue="en" />
            <div>
              <Button type="submit" kind="primary" busy={make.isPending}>
                {t("courses.create")}
              </Button>
            </div>
          </form>
        </Dialog>
      )}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("banks.none")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((b) => (
          <li key={b.id} className="flex flex-wrap items-center justify-between gap-x-6">
            <Link to={`/courses/questions/${b.id}`} className="inline-flex min-h-11 items-center">
              <In language={b.language}>{b.title}</In>
            </Link>
            <span className="text-muted">
              <LanguageName code={b.language} />, {t("banks.count", { n: b.count })}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function AddFile({ kind, onClose }: { kind: "package" | "video"; onClose: () => void }) {
  const { t } = useI18n();
  const add = useChange<unknown>(onClose);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const file = new FormData(form).get("file");
    const title = formValues(form)["title"] ?? "";
    const watermark = ticked(form, "watermark").length > 0;
    if (!(file instanceof File) || add.isPending) return;
    add.mutate(async () => {
      const upload_id = await upload(kind, file);
      return kind === "package"
        ? unwrap(client.POST("/api/courseware", { body: { upload_id, title } }))
        : unwrap(client.POST("/api/videos", { body: { upload_id, title, watermark } }));
    });
  };
  return (
    <Dialog title={t(kind === "package" ? "files.addPackage" : "files.addVideo")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={add.error} />
        <TextField name="title" label={t("courses.name")} required maxLength={200} />
        <TextField
          name="file"
          type="file"
          required
          accept={kind === "package" ? ".zip" : ".mp4,.mov,.webm"}
          label={t("studio.file")}
          hint={t(kind === "package" ? "files.packageHint" : "files.videoHint")}
        />
        {kind === "video" && <Check name="watermark" label={t("files.watermark")} hint={t("files.watermarkHint")} />}
        {add.isPending && <Notice>{t("studio.uploading")}</Notice>}
        <div>
          <Button type="submit" kind="primary" busy={add.isPending}>
            {t("files.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Preview({ item }: { item: Schemas["CoursewareOut"] }) {
  const { t } = useI18n();
  const open = useMutation({
    mutationFn: () => unwrap(client.POST("/api/courseware/{courseware_id}/preview", { params: { path: { courseware_id: item.id } } })),
  });
  return (
    <>
      <Button busy={open.isPending} onClick={() => open.mutate()} aria-label={t("files.previewOf", { name: item.title })}>
        {t("files.preview")}
      </Button>
      <ErrorNotice error={open.error} />
      {open.data && (
        <Dialog wide title={item.title} onClose={() => open.reset()}>
          <p className="mb-3">{t("files.previewHelp")}</p>
          <PackageView launch={open.data} />
        </Dialog>
      )}
    </>
  );
}

function Packages() {
  const { t } = useI18n();
  const list = useCourseware();
  const [adding, setAdding] = useState(false);
  return (
    <Panel title={t("courses.packages")}>
      <p className="max-w-prose">{t("files.packagesHelp")}</p>
      <div>
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("files.addPackage")}
        </Button>
      </div>
      {adding && <AddFile kind="package" onClose={() => setAdding(false)} />}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("files.noPackages")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((p) => (
          <li key={p.id} className="grid gap-2 py-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3>{p.title}</h3>
              <StateTag state={p.status} group="files" />
            </div>
            {p.reason && <Notice kind="error">{named(t, "files", p.reason)}</Notice>}
            {p.status === "ready" && (
              <p className="text-muted">
                {named(t, "standard", p.standard ?? "")}, {t("files.items", { n: p.items })}, {t("files.megabytes", { n: Math.max(0.1, Math.round(p.size / 1e5) / 10) })}
              </p>
            )}
            {p.warnings.map((w) => (
              <Notice key={w}>{named(t, "files", w)}</Notice>
            ))}
            {p.status === "ready" && (
              <div>
                <Preview item={p} />
              </div>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function Captions({ video, onClose }: { video: Schemas["VideoOut"]; onClose: () => void }) {
  const { t } = useI18n();
  const save = useChange<Schemas["CaptionsSaved"]>((r) => {
    if (r.saved) onClose();
  });
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const file = new FormData(e.currentTarget).get("file");
    if (save.isPending) return;
    save.mutate(async () => {
      const text = file instanceof File && file.size > 0 ? await file.text() : (v["text"] ?? "");
      return unwrap(client.PUT("/api/videos/{video_id}/captions", { params: { path: { video_id: video.id } }, body: { language: v["language"] ?? "en", text } }));
    });
  };
  return (
    <Dialog title={t("files.captions")} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={save.error} />
        {save.data && !save.data.saved && (
          <Notice kind="error">
            <p>{t("files.captionProblems")}</p>
            <ul>
              {save.data.problems.slice(0, 20).map((p, i) => (
                <li key={i}>{t("files.captionLine", { line: p.line, problem: named(t, "captions", p.code) })}</li>
              ))}
            </ul>
          </Notice>
        )}
        <LanguageSelect name="language" label={t("courses.language")} defaultValue="en" />
        <TextField name="file" type="file" accept=".vtt,.srt" label={t("studio.file")} hint={t("files.captionsHint")} />
        <TextArea name="text" label={t("files.captionsText")} rows={6} maxLength={600000} />
        <div>
          <Button type="submit" kind="primary" busy={save.isPending}>
            {t("app.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function VideoRow({ video: v }: { video: Schemas["VideoOut"] }) {
  const { t } = useI18n();
  const [captions, setCaptions] = useState(false);
  const open = useMutation({ mutationFn: () => unwrap(client.POST("/api/videos/{video_id}/play", { params: { path: { video_id: v.id } } })) });
  return (
    <li className="grid gap-3 py-4 sm:grid-cols-[10rem_1fr]">
      {v.thumbnail ? <img src={v.thumbnail} alt="" className="w-full max-w-40 rounded-md" /> : <div aria-hidden className="hidden sm:block" />}
      <div className="grid gap-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3>{v.title}</h3>
          <StateTag state={v.status} group="files" />
        </div>
        {v.reason && <Notice kind="error">{named(t, "files", v.reason)}</Notice>}
        {v.status === "ready" && (
          <>
            <p className="text-muted">
              {clock(v.seconds)}, {v.renditions.join(", ")}
              {v.watermark && `, ${t("files.watermarked")}`}
            </p>
            {v.captions.length === 0 ? (
              <Notice>{t("files.noCaptions")}</Notice>
            ) : (
              <p>
                {t("video.captions")}: {v.captions.map((c, i) => [i > 0 && ", ", <LanguageName key={c} code={c} />])}
              </p>
            )}
            <div className="flex flex-wrap gap-3">
              <Button busy={open.isPending} onClick={() => open.mutate()} aria-label={t("files.previewOf", { name: v.title })}>
                {t("files.preview")}
              </Button>
              <Button onClick={() => setCaptions(true)} aria-label={t("files.captionsOf", { name: v.title })}>
                {t("files.captions")}
              </Button>
            </div>
          </>
        )}
        <ErrorNotice error={open.error} />
        {captions && <Captions video={v} onClose={() => setCaptions(false)} />}
        {open.data && (
          <Dialog wide title={v.title} onClose={() => open.reset()}>
            <VideoView key={open.data.id} session={open.data} language="en" onAgain={() => open.mutate()} />
          </Dialog>
        )}
      </div>
    </li>
  );
}

function Videos() {
  const { t } = useI18n();
  const list = useVideos();
  const [adding, setAdding] = useState(false);
  return (
    <Panel title={t("courses.videos")}>
      <div>
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("files.addVideo")}
        </Button>
      </div>
      {adding && <AddFile kind="video" onClose={() => setAdding(false)} />}
      {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
      {list.isPending && <Loading />}
      {list.data?.length === 0 && <p>{t("files.noVideos")}</p>}
      <ul className="divide-y divide-line">
        {list.data?.map((v) => (
          <VideoRow key={v.id} video={v} />
        ))}
      </ul>
    </Panel>
  );
}

function Usage() {
  const { t, language } = useI18n();
  const key = useKeys();
  const usage = useQuery({ queryKey: key("usage"), queryFn: ({ signal }) => unwrap(client.GET("/api/usage", { signal })) });
  return (
    <Panel title={t("courses.usage")}>
      <p className="max-w-prose">{t("usage.help")}</p>
      {usage.error && <ErrorNotice error={usage.error} onRetry={() => void usage.refetch()} />}
      {usage.isPending && <Loading />}
      {usage.data?.length === 0 && <p>{t("usage.none")}</p>}
      {usage.data && usage.data.length > 0 && (
        <Table
          caption={t("courses.usage")}
          rows={usage.data}
          rowKey={(u) => `${u.day} ${u.meter}`}
          columns={[
            { label: t("usage.day"), cell: (u) => day(u.day, language) },
            { label: t("usage.meter"), cell: (u) => named(t, "usage", u.meter) },
            { label: t("usage.amount"), cell: (u) => new Intl.NumberFormat(language, { maximumFractionDigits: 1 }).format(u.amount) },
          ]}
        />
      )}
    </Panel>
  );
}

const VIEWS: readonly (readonly [string, Key])[] = [
  ["courses", "nav.courses"],
  ["questions", "courses.questions"],
  ["packages", "courses.packages"],
  ["videos", "courses.videos"],
];

export function Component() {
  const { t } = useI18n();
  const { can } = useMe();
  const view = useView(["courses", "questions", "packages", "videos", "usage"]);
  const usage = can("usage.view");
  return (
    <Page title={t("nav.courses")}>
      <Views label={t("courses.views")} now={view} views={usage ? [...VIEWS, ["usage", "courses.usage"]] : VIEWS} />
      {view === "courses" && <CourseList />}
      {view === "questions" && <Banks />}
      {view === "packages" && <Packages />}
      {view === "videos" && <Videos />}
      {view === "usage" && usage && <Usage />}
    </Page>
  );
}
