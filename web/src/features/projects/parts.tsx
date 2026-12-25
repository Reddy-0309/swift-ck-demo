import { SelectField, Tag } from "@/design/ui";
import { named } from "@/lib/content";
import { useI18n } from "@/lib/i18n";
import type { Deliverable, Project } from "./data";

/** What is true about a deliverable now, always in words. */
export function Facts({ item }: { item: Deliverable }) {
  const { t } = useI18n();
  const tasks = item.tasks.filter((x) => x.stage_id === item.stage_id);
  return (
    <span className="flex flex-wrap gap-2">
      {item.overdue && <Tag kind="bad">{t("projects.overdue")}</Tag>}
      {item.rounds > 0 && (
        <Tag kind={item.round > item.rounds ? "bad" : "plain"}>{t("projects.round", { n: item.round, all: item.rounds })}</Tag>
      )}
      {tasks.length > 0 && <Tag>{t("projects.tasksDone", { n: tasks.filter((x) => x.done).length, all: tasks.length })}</Tag>}
      {item.open_comments > 0 && <Tag kind="strong">{t("projects.comments", { n: item.open_comments })}</Tag>}
    </span>
  );
}

/** Why it cannot go on, one reason for each line. */
export function Blockers({ item }: { item: Deliverable }) {
  const { t } = useI18n();
  if (!item.blockers.length) return null;
  return (
    <div>
      <p className="font-semibold">{t("board.before")}</p>
      <ul className="ms-5 list-disc">
        {item.blockers.map((b) => (
          <li key={b}>{named(t, "blocker", b)}</li>
        ))}
      </ul>
    </div>
  );
}

/** Somebody of the team. A person who left the team stays while they are chosen. */
export function CrewField({ name, label, hint, crew, now, nowName }: { name: string; label: string; hint?: string; crew: Project["crew"]; now: string | null | undefined; nowName: string | null | undefined }) {
  const { t } = useI18n();
  return (
    <SelectField name={name} label={label} {...(hint ? { hint } : {})} defaultValue={now ?? ""}>
      <option value="">{t("studio.none")}</option>
      {now && !crew.some((c) => c.ref === now) && <option value={now}>{nowName}</option>}
      {crew.map((c) => (
        <option key={c.ref} value={c.ref}>
          {c.name}
        </option>
      ))}
    </SelectField>
  );
}
