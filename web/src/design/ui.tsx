import { CircleAlert, CircleCheck, Info } from "lucide-react";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { ApiError } from "@/lib/api";
import { direction, useI18n, type Translate } from "@/lib/i18n";
import { en, type Key } from "@/locales/en";

type Kind = "plain" | "primary" | "danger";
const BUTTON: Record<Kind, string> = { plain: "btn", primary: "btn btn-primary", danger: "btn btn-danger" };

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  kind?: Kind;
  busy?: boolean;
}

/**
 * While busy the button ignores clicks but is not ``disabled``: a disabled button loses focus, and
 * a keyboard user would have to start again from the top of the page.
 */
export function Button({ kind = "plain", busy = false, className = "", onClick, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      className={`${BUTTON[kind]} ${className}`}
      aria-disabled={busy || undefined}
      onClick={(e) => {
        if (busy) e.preventDefault();
        else onClick?.(e);
      }}
    />
  );
}

interface FieldParts {
  label: string;
  hint?: string | undefined;
  error?: string | undefined;
}

function useField({ hint, error }: FieldParts) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ");
  return {
    id,
    control: {
      id,
      className: "control",
      "aria-invalid": error ? true : undefined,
      "aria-describedby": described || undefined,
    },
  };
}

function FieldFrame({ id, label, hint, error, children }: FieldParts & { id: string; children: ReactNode }) {
  return (
    <div className="grid gap-1">
      <label htmlFor={id} className="font-semibold">
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-muted">
          {hint}
        </p>
      )}
      {children}
      {error && (
        <p id={`${id}-error`} className="flex gap-1.5 text-sm font-semibold text-danger">
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {error}
        </p>
      )}
    </div>
  );
}

export function TextField(props: FieldParts & InputHTMLAttributes<HTMLInputElement>) {
  const { label, hint, error, ...input } = props;
  const field = useField(props);
  return (
    <FieldFrame id={field.id} label={label} hint={hint} error={error}>
      <input type="text" {...input} {...field.control} />
    </FieldFrame>
  );
}

export function TextArea(props: FieldParts & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const { label, hint, error, className = "", ...area } = props;
  const field = useField(props);
  return (
    <FieldFrame id={field.id} label={label} hint={hint} error={error}>
      <textarea rows={2} {...area} {...field.control} className={`control field-sizing-content ${className}`} />
    </FieldFrame>
  );
}

export function SelectField(props: FieldParts & SelectHTMLAttributes<HTMLSelectElement>) {
  const { label, hint, error, children, ...select } = props;
  const field = useField(props);
  return (
    <FieldFrame id={field.id} label={label} hint={hint} error={error}>
      <select {...select} {...field.control}>
        {children}
      </select>
    </FieldFrame>
  );
}

export function Check({
  label,
  hint,
  ...input
}: { label: ReactNode; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="flex min-h-11 items-center gap-3">
        <input
          {...input}
          id={id}
          type="checkbox"
          className="size-5 shrink-0 accent-brand"
          aria-describedby={hint ? `${id}-hint` : undefined}
        />
        <span>{label}</span>
      </label>
      {hint && (
        <p id={`${id}-hint`} className="ms-8 text-sm text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

const NOTICE = {
  info: { icon: Info, style: "border-control", role: "status" },
  done: { icon: CircleCheck, style: "border-safe text-safe", role: "status" },
  error: { icon: CircleAlert, style: "border-danger text-danger", role: "alert" },
} as const;

export function Notice({ kind = "info", children }: { kind?: keyof typeof NOTICE; children: ReactNode }) {
  const { icon: Icon, style, role } = NOTICE[kind];
  return (
    <div role={role} className={`flex gap-2.5 rounded-md border bg-surface px-3 py-2.5 ${style}`}>
      <Icon aria-hidden className="mt-0.5 size-5 shrink-0" />
      <div className="min-w-0 text-ink">{children}</div>
    </div>
  );
}

/** The catalogue first, then the message from the service, which is always safe to show. */
export function errorText(error: unknown, t: Translate): string {
  const code = error instanceof ApiError ? error.code : "internal";
  const key = `error.${code}`;
  if (key in en) return t(key as Key);
  return error instanceof ApiError ? error.message : t("error.internal");
}

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  const reference = error instanceof ApiError && error.status >= 500 ? error.reference : "";
  return (
    <Notice kind="error">
      <p>{errorText(error, t)}</p>
      {reference && (
        <p className="text-sm text-muted">
          {t("app.reference", { id: "" })}
          <bdi>{reference}</bdi>
        </p>
      )}
      {onRetry && (
        <Button className="mt-2" onClick={onRetry}>
          {t("app.retry")}
        </Button>
      )}
    </Notice>
  );
}

const TAG = {
  plain: "border-line text-muted",
  good: "border-safe text-safe",
  bad: "border-danger text-danger",
  strong: "border-control text-ink",
} as const;

/** A short fact about a thing. The words carry the meaning; the colour only helps to scan. */
export function Tag({ kind = "plain", children }: { kind?: keyof typeof TAG; children: ReactNode }) {
  return <span className={`inline-block rounded-sm border bg-surface px-2 text-sm font-semibold ${TAG[kind]}`}>{children}</span>;
}

export function Loading() {
  const { t } = useI18n();
  return (
    <p role="status" className="py-6 text-muted">
      {t("app.loading")}
    </p>
  );
}

export function Panel({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <section className="grid gap-4 rounded-lg border border-line bg-surface p-4 sm:p-5">
      {title && <h2>{title}</h2>}
      {children}
    </section>
  );
}

/** ``language`` is for a title that is content, such as the name of a course. */
export function Page({ title, language, actions, children }: { title: string; language?: string | undefined; actions?: ReactNode; children: ReactNode }) {
  const { t } = useI18n();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = `${title} | ${t("app.name")}`;
  }, [title, t]);
  // Move focus to the new page's heading, so screen readers announce where the person is.
  useEffect(() => heading.current?.focus({ preventScroll: true }), []);
  return (
    <div className="grid gap-5">
      <div className="no-print flex flex-wrap items-center justify-between gap-3">
        <h1 ref={heading} tabIndex={-1} lang={language} dir={language && direction(language)} className="outline-none">
          {title}
        </h1>
        {actions}
      </div>
      {children}
    </div>
  );
}

/** The browser's own modal: it traps focus, closes on Escape and returns focus by itself. */
export function Dialog({ title, wide = false, onClose, children }: { title: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  const { t } = useI18n();
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  // A layout effect closes the dialog while it is still in the page, so the browser returns focus.
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      className={wide ? "wide" : undefined}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <div className="mb-4 flex items-start justify-between gap-3">
        <h2 id={id}>{title}</h2>
        <Button onClick={onClose}>{t("app.close")}</Button>
      </div>
      {children}
    </dialog>
  );
}

export interface Column<T> {
  label: string;
  cell: (row: T) => ReactNode;
}

export function Table<T>({
  caption,
  columns,
  rows,
  rowKey,
}: {
  caption: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
}) {
  // On a phone the CSS turns rows into blocks, and browsers then drop the table meaning.
  /* eslint-disable jsx-a11y/no-redundant-roles, jsx-a11y/no-interactive-element-to-noninteractive-role */
  return (
    <table className="table" role="table">
      <caption className="sr-only">{caption}</caption>
      <thead role="rowgroup">
        <tr role="row">
          {columns.map((c) => (
            <th key={c.label} role="columnheader" scope="col">
              {c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody role="rowgroup">
        {rows.map((row) => (
          <tr key={rowKey(row)} role="row">
            {columns.map((c) => (
              <td key={c.label} role="cell" data-label={c.label}>
                {c.cell(row)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
