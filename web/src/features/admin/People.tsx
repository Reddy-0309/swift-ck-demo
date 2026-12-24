import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";
import { useMe } from "@/app/session";
import { Button, Check, Dialog, ErrorNotice, Loading, Notice, Page, Panel, SelectField, Table, TextField } from "@/design/ui";
import { client, unwrap, type Person, type Schemas } from "@/lib/api";
import { roleName } from "@/lib/format";
import { isLanguage, LANGUAGES, useI18n } from "@/lib/i18n";
import { PersonForm, type PersonValues } from "./PersonForm";

const PAGE = 25;
const STATUSES = ["active", "invited", "suspended", "deactivated"] as const;
type Status = (typeof STATUSES)[number];
const isStatus = (value: string): value is Status => (STATUSES as readonly string[]).includes(value);

interface Handover {
  name: string;
  code: string | null | undefined;
}

function CodeDialog({ handover, onClose }: { handover: Handover; onClose: () => void }) {
  const { t } = useI18n();
  return (
    <Dialog title={t("people.codeTitle", { name: handover.name })} onClose={onClose}>
      {handover.code ? (
        <>
          <p className="mb-3">{t("people.codeHelp")}</p>
          <p className="rounded-md border border-line bg-paper p-4 text-center text-2xl font-bold break-all tabular-nums">
            <bdi>{handover.code}</bdi>
          </p>
        </>
      ) : (
        <p>{t("people.codeMailed")}</p>
      )}
    </Dialog>
  );
}

function AddPerson({ onClose, onAdded }: { onClose: () => void; onAdded: (h: Handover | null) => void }) {
  const { t } = useI18n();
  const add = useMutation({
    mutationFn: (body: PersonValues) => unwrap(client.POST("/api/users", { body })),
    onSuccess: ({ user, one_time_code }) =>
      onAdded(user.is_minor ? null : { name: user.display_name, code: one_time_code }),
  });
  return (
    <Dialog title={t("people.add")} onClose={onClose}>
      <div className="grid gap-4">
        <ErrorNotice error={add.error} />
        <PersonForm error={add.error} busy={add.isPending} onSave={(v) => add.mutate(v)} />
      </div>
    </Dialog>
  );
}

function EditPerson({ person, onClose, onCode }: { person: Person; onClose: () => void; onCode: (h: Handover) => void }) {
  const { t } = useI18n();
  const { me } = useMe();
  const queries = useQueryClient();
  const [clearMfa, setClearMfa] = useState(false);
  const save = useMutation({
    mutationFn: (changes: Omit<Schemas["UserChange"], "row_version">) =>
      unwrap(
        client.PATCH("/api/users/{user_id}", {
          params: { path: { user_id: person.id } },
          body: { ...changes, row_version: person.row_version },
        }),
      ),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: ["people"] });
      onClose();
    },
  });
  const reset = useMutation({
    mutationFn: () =>
      unwrap(
        client.POST("/api/users/{user_id}/reset", {
          params: { path: { user_id: person.id } },
          body: { clear_mfa: clearMfa },
        }),
      ),
    onSuccess: ({ one_time_code }) => onCode({ name: person.display_name, code: one_time_code }),
  });
  const own = person.id === me.id;
  const open = person.status === "active" || person.status === "invited";
  return (
    <Dialog title={t("people.edit", { name: person.display_name })} onClose={onClose}>
      <div className="grid gap-5">
        <ErrorNotice error={save.error ?? reset.error} />
        <PersonForm
          person={person}
          error={save.error}
          busy={save.isPending}
          onSave={(v) =>
            save.mutate({
              display_name: v.display_name,
              email: v.email,
              language: v.language,
              work_role: v.work_role,
              department: v.department,
              location: v.location,
              is_minor: v.is_minor,
              roles: v.roles,
              review_languages: v.review_languages,
            })
          }
        />
        {!own && !person.is_minor && (
          <div className="grid gap-2 border-t border-line pt-4">
            {open && (
              <>
                <Check label={t("people.clearMfa")} checked={clearMfa} onChange={(e) => setClearMfa(e.target.checked)} />
                <div className="flex flex-wrap gap-2">
                  <Button busy={reset.isPending} onClick={() => reset.mutate()}>
                    {t("people.reset")}
                  </Button>
                  <Button kind="danger" busy={save.isPending} onClick={() => save.mutate({ status: "suspended" })}>
                    {t("people.suspend")}
                  </Button>
                </div>
              </>
            )}
            {!open && (
              <div>
                <Button busy={save.isPending} onClick={() => save.mutate({ status: "active" })}>
                  {t("people.activate")}
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}

export function Component() {
  const { t } = useI18n();
  const { org } = useMe();
  const queries = useQueryClient();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<Status | "">("");
  const [offset, setOffset] = useState(0);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Person | null>(null);
  const [handover, setHandover] = useState<Handover | null>(null);
  const term = useDeferredValue(search);
  const list = useQuery({
    queryKey: ["people", org.id, term, status, offset],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/api/users", {
          params: { query: { search: term, limit: PAGE, offset, ...(status ? { status } : {}) } },
          signal,
        }),
      ),
    placeholderData: keepPreviousData,
  });
  const total = list.data?.total ?? 0;
  return (
    <Page
      title={t("people.title")}
      actions={
        <Button kind="primary" onClick={() => setAdding(true)}>
          {t("people.add")}
        </Button>
      }
    >
      <Panel>
        <div className="grid items-end gap-4 sm:grid-cols-[2fr_1fr]">
          <TextField
            type="search"
            label={t("people.search")}
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
          />
          <SelectField
            label={t("people.status")}
            value={status}
            onChange={(e) => {
              setStatus(isStatus(e.target.value) ? e.target.value : "");
              setOffset(0);
            }}
          >
            <option value="">{t("people.all")}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </SelectField>
        </div>
        {list.error && <ErrorNotice error={list.error} onRetry={() => void list.refetch()} />}
        {list.isPending && <Loading />}
        {list.data?.items.length === 0 && <Notice>{t("people.none")}</Notice>}
        {list.data && list.data.items.length > 0 && (
          <>
            <Table
              caption={t("people.title")}
              rows={list.data.items}
              rowKey={(p) => p.id}
              columns={[
                {
                  label: t("people.name"),
                  cell: (p) => (
                    <button type="button" className="min-h-11 text-start font-semibold text-brand underline underline-offset-4 lg:min-h-0" onClick={() => setEditing(p)}>
                      <bdi>{p.display_name}</bdi>
                    </button>
                  ),
                },
                { label: t("people.login"), cell: (p) => <bdi>{p.login_id}</bdi> },
                { label: t("people.roles"), cell: (p) => p.roles.map(roleName).join(", ") },
                {
                  label: t("people.language"),
                  cell: (p) => <span lang={p.language}>{isLanguage(p.language) ? LANGUAGES[p.language] : p.language}</span>,
                },
                {
                  label: t("people.status"),
                  cell: (p) => `${isStatus(p.status) ? t(`status.${p.status}`) : p.status}${p.is_minor ? `, ${t("people.minor").toLowerCase()}` : ""}`,
                },
              ]}
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p role="status">{t("people.count", { from: offset + 1, to: Math.min(offset + PAGE, total), total })}</p>
              <div className="flex gap-2">
                <Button disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
                  {t("people.previous")}
                </Button>
                <Button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
                  {t("people.next")}
                </Button>
              </div>
            </div>
          </>
        )}
      </Panel>
      {adding && (
        <AddPerson
          onClose={() => setAdding(false)}
          onAdded={(h) => {
            setAdding(false);
            setHandover(h);
            void queries.invalidateQueries({ queryKey: ["people"] });
          }}
        />
      )}
      {editing && (
        <EditPerson
          person={editing}
          onClose={() => setEditing(null)}
          onCode={(h) => {
            setEditing(null);
            setHandover(h);
          }}
        />
      )}
      {handover && <CodeDialog handover={handover} onClose={() => setHandover(null)} />}
    </Page>
  );
}
