import { useState, type SyntheticEvent } from "react";
import { useMe } from "@/app/session";
import { Button, Check, ErrorNotice, SelectField, Tag, TextArea, TextField } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap, type Schemas } from "@/lib/api";
import { named } from "@/lib/content";
import { clock, dateTime } from "@/lib/format";
import { formValues, ticked } from "@/lib/forms";
import { useI18n, type Translate } from "@/lib/i18n";
import type { ClientBuild, Pin, StaffBuild } from "./data";

export type Anchor = Schemas["PinNew"]["anchor"];
type State = Schemas["PinState"]["state"];
type Crew = Schemas["Crew"][];
const CATEGORIES = ["content", "design", "language", "technical", "accessibility"] as const;

/** In words, where a comment belongs. */
export function whereIs(t: Translate, build: ClientBuild | StaffBuild, a: Anchor): string {
  if (a.page != null) return t("review.onPage", { n: a.page });
  if (a.seconds != null) return t("review.atTime", { time: clock(a.seconds) });
  if (a.scene != null) {
    const i = build.scenes.findIndex((s) => s.key === a.scene);
    // On a live build people write the name of the screen themselves.
    return i < 0 ? t("review.onScreen", { name: a.scene }) : t("review.onScene", { n: i + 1, title: build.scenes[i]?.title ?? "" });
  }
  return t("review.general");
}

export function CommentForm({ build, anchor, screen, staff, onDone }: {
  build: ClientBuild | StaffBuild;
  anchor: Anchor;
  /** A live build cannot say which screen is open. */
  screen: boolean;
  staff: boolean;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const crew: Crew = "crew" in build ? build.crew : [];
  const add = useChange<unknown>(onDone);
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    const body = {
      category: CATEGORIES.find((c) => c === v["category"]) ?? ("content" as const),
      anchor: screen && v["screen"] ? { ...anchor, scene: v["screen"] } : anchor,
      body: v["body"] ?? "",
    };
    const internal = ticked(e.currentTarget, "internal").length > 0;
    const params = { path: { build_id: build.id } };
    if (add.isPending) return;
    add.mutate(() =>
      staff
        ? unwrap(client.POST("/api/builds/{build_id}/comments", { params, body: { ...body, internal, owner_ref: v["owner"] || null } }))
        : unwrap(client.POST("/api/client/builds/{build_id}/comments", { params, body })),
    );
  };
  return (
    <form className="grid gap-4 rounded-lg border-2 border-accent bg-surface p-4" onSubmit={submit} aria-label={t("review.new")}>
      <p className="font-semibold">{whereIs(t, build, anchor)}</p>
      <ErrorNotice error={add.error} />
      {screen && <TextField name="screen" label={t("review.whichScreen")} hint={t("review.whichScreenHint")} maxLength={64} required />}
      {/* The form opens because somebody chose a place, so that is where they want to write. */}
      {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
      <TextArea name="body" label={t("review.comment")} required maxLength={4000} rows={3} autoFocus />
      <SelectField name="category" label={t("review.category")}>
        {CATEGORIES.map((c) => (
          <option key={c} value={c}>
            {t(`category.${c}`)}
          </option>
        ))}
      </SelectField>
      {staff && (
        <>
          <SelectField name="owner" label={t("review.owner")}>
            <option value="">{t("studio.none")}</option>
            {crew.map((c) => (
              <option key={c.ref} value={c.ref}>
                {c.name}
              </option>
            ))}
          </SelectField>
          <Check name="internal" label={t("review.internal")} hint={t("review.internalHint")} />
        </>
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" kind="primary" busy={add.isPending}>
          {t("review.send")}
        </Button>
        <Button onClick={onDone}>{t("app.cancel")}</Button>
      </div>
    </form>
  );
}

function Reply({ pin, staff }: { pin: Pin; staff: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const send = useChange<unknown>(() => setOpen(false));
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = formValues(e.currentTarget)["body"] ?? "";
    const internal = ticked(e.currentTarget, "internal").length > 0;
    const params = { path: { pin_id: pin.id } };
    if (send.isPending) return;
    send.mutate(() =>
      staff
        ? unwrap(client.POST("/api/pins/{pin_id}/replies", { params, body: { body, internal } }))
        : unwrap(client.POST("/api/client/pins/{pin_id}/replies", { params, body: { body } })),
    );
  };
  if (!open) return <Button onClick={() => setOpen(true)}>{t("review.reply")}</Button>;
  return (
    <form className="grid w-full gap-3" onSubmit={submit}>
      <ErrorNotice error={send.error} />
      <TextArea name="body" label={t("review.answer")} required maxLength={4000} />
      {staff && !("internal" in pin && pin.internal) && <Check name="internal" label={t("review.internal")} />}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" kind="primary" busy={send.isPending}>
          {t("review.sendReply")}
        </Button>
        <Button onClick={() => setOpen(false)}>{t("app.cancel")}</Button>
      </div>
    </form>
  );
}

export function Comment({ build, pin, number, staff, chosen, onShow }: {
  build: ClientBuild | StaffBuild;
  pin: Pin;
  number: number;
  staff: boolean;
  chosen: boolean;
  onShow: (() => void) | null;
}) {
  const { t } = useI18n();
  const { can } = useMe();
  const change = useChange<unknown>();
  const params = { path: { pin_id: pin.id } };
  const set = (state: State) => change.mutate(() => unwrap(client.PUT("/api/pins/{pin_id}/state", { params, body: { state, row_version: pin.row_version } })));
  const own = (owner_ref: string | null) => change.mutate(() => unwrap(client.PUT("/api/pins/{pin_id}/owner", { params, body: { owner_ref, row_version: pin.row_version } })));
  const crew: Crew = "crew" in build ? build.crew : [];
  const step = (state: State, text: string) => (
    <Button busy={change.isPending} onClick={() => set(state)}>
      {text}
    </Button>
  );
  return (
    <li id={`comment-${pin.id}`} tabIndex={-1} className={`grid gap-2 border-s-4 py-3 ps-3 ${chosen ? "border-accent" : "border-line"}`}>
      <p className="flex flex-wrap items-center gap-2">
        <strong>
          <bdi>{number}</bdi>
        </strong>
        <Tag kind={pin.state === "verified" ? "good" : "strong"}>{named(t, "pinState", pin.state)}</Tag>
        <Tag>{named(t, "category", pin.category)}</Tag>
        {"internal" in pin && pin.internal && <Tag kind="strong">{t("review.internal")}</Tag>}
      </p>
      <p className="text-sm text-muted">
        {whereIs(t, build, pin.anchor)}
        {pin.build !== build.number && `, ${t("review.fromBuild", { n: pin.build })}`}. {pin.by ?? t("audit.system")}
        {pin.by_client && staff && ` (${t("review.client")})`}, {dateTime(pin.created_at, "en")}
      </p>
      <p className="whitespace-pre-line">{pin.body}</p>
      {pin.replies.length > 0 && (
        <ul className="grid gap-2 ps-4">
          {pin.replies.map((r) => (
            <li key={r.id}>
              <p className="text-sm text-muted">
                {r.by ?? t("audit.system")}, {dateTime(r.at, "en")} {"internal" in r && r.internal && <Tag kind="strong">{t("review.internal")}</Tag>}
              </p>
              <p className="whitespace-pre-line">{r.body}</p>
            </li>
          ))}
        </ul>
      )}
      <ErrorNotice error={change.error} />
      {"owner_ref" in pin && (
        <SelectField label={t("review.owner")} value={pin.owner_ref ?? ""} onChange={(e) => own(e.target.value || null)}>
          <option value="">{t("studio.none")}</option>
          {pin.owner_ref && !crew.some((c) => c.ref === pin.owner_ref) && <option value={pin.owner_ref}>{pin.owner}</option>}
          {crew.map((c) => (
            <option key={c.ref} value={c.ref}>
              {c.name}
            </option>
          ))}
        </SelectField>
      )}
      <div className="flex flex-wrap gap-2">
        {onShow && <Button onClick={onShow}>{t("review.show")}</Button>}
        {staff && pin.state === "open" && step("resolved", t("review.resolve"))}
        {pin.may_verify && pin.state === "resolved" && step("verified", t("review.verify"))}
        {pin.may_verify && pin.state !== "open" && step("open", t("review.reopen"))}
        {(staff || can("review.comment")) && <Reply pin={pin} staff={staff} />}
      </div>
    </li>
  );
}
