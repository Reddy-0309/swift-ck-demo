import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useSession } from "../../app/session";
import { api } from "../../lib/api";
import { CONTEXT_LABELS } from "../../lib/labels";
import type { ContextOptions } from "../../lib/types";
import { useQuery } from "../../lib/useApi";
import { useField } from "../../layouts/FieldLayout";
import { Icon, type IconName } from "../../ui/icons";
import { ErrorNotice } from "../../ui/kit";

const TASK_ICONS: Record<string, IconName> = {
  "T-PICKUP": "truck",
  "T-COD-REVIEW": "cash",
  "T-RETURNS": "returns",
  "T-CONV-INSPECT": "cog",
  "T-LOTO": "lock",
  "T-FORKLIFT-CHECK": "forklift",
  "T-CASH-OPEN": "cash",
  "T-KYC-CHECK": "idcard",
  "T-SUSPICIOUS-TXN": "alert",
  "T-SPILL": "drop",
  "T-FIRE-CHECK": "flame",
  "T-CUSTOMER-INJURY": "shield",
  "T-FORM-APPLICANT": "idcard",
  "T-FORM-ADDRESS": "file",
  "T-VERIFY-INCOME": "checklist",
};

export default function FieldHome() {
  const { user } = useSession();
  const { t, language } = useField();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const options = useQuery(() => api.get<ContextOptions>("/knowledge/context-options"), []);

  function search(event: FormEvent) {
    event.preventDefault();
    if (query.trim()) navigate(`/field/guide?q=${encodeURIComponent(query.trim())}`);
  }

  const tasks = options.data?.tasks ?? [];
  return (
    <>
      <h1>
        {t.hello}, {user?.display_name.replace(/\s*\(.*\)/, "")}
      </h1>
      <form className="field-search" onSubmit={search} role="search">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t.searchPlaceholder} aria-label={t.search} />
        <button type="submit" className="btn" aria-label={t.search}>
          <Icon name="search" />
        </button>
      </form>
      <p className="question">{t.chooseTask}</p>
      <ErrorNotice error={options.error} />
      {options.loading && !options.data && <p className="muted">…</p>}
      {options.data && tasks.length === 0 && <p className="muted">{t.noTasks}</p>}
      <div className="tiles">
        {tasks.map((task) => (
          <Link key={task.code} className="tile" to={`/field/guide?task=${encodeURIComponent(task.code)}`}>
            <span className="tile-icon">
              <Icon name={TASK_ICONS[task.code] ?? "book"} size={22} />
            </span>
            <strong>{CONTEXT_LABELS[language][task.code] ?? task.label}</strong>
            <Icon name="chevronRight" />
          </Link>
        ))}
      </div>
    </>
  );
}
