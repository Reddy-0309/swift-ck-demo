import { useState, type SyntheticEvent } from "react";
import { Link } from "react-router";
import { Button, Dialog, ErrorNotice, SelectField, TextArea } from "@/design/ui";
import { useChange } from "@/features/knowledge/data";
import { client, unwrap } from "@/lib/api";
import { dayIn } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { useI18n } from "@/lib/i18n";
import type { Deliverable, Project } from "./data";
import { Blockers, Facts } from "./parts";

function useMove(onDone: () => void) {
  const move = useChange<unknown>(onDone);
  return {
    ...move,
    go: (item: Deliverable, stage_id: string, note = "") =>
      move.mutate(() =>
        unwrap(
          client.POST("/api/deliverables/{deliverable_id}/move", {
            params: { path: { deliverable_id: item.id } },
            body: { stage_id, note, row_version: item.row_version },
          }),
        ),
      ),
  };
}

/** The same move as dragging, for the keyboard, for touch and for going back with a reason. */
export function MoveDialog({ project, item, to, onClose }: { project: Project; item: Deliverable; to?: string; onClose: () => void }) {
  const { t } = useI18n();
  const move = useMove(onClose);
  const at = project.stages.findIndex((s) => s.id === item.stage_id);
  // One stage forward at a time, and any distance back.
  const choices = project.stages.filter((_, i) => i !== at && i <= at + 1);
  const next = project.stages[at + 1];
  const [stage, setStage] = useState(to ?? next?.id ?? choices[0]?.id ?? "");
  const back = project.stages.findIndex((s) => s.id === stage) < at;
  const submit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!move.isPending) move.go(item, stage, formValues(e.currentTarget)["note"]);
  };
  return (
    <Dialog title={t("board.moveNamed", { name: item.title })} onClose={onClose}>
      <form className="grid gap-4" onSubmit={submit}>
        <ErrorNotice error={move.error} />
        <p>
          {t("board.now")} <strong>{project.stages[at]?.title}</strong>
        </p>
        <SelectField label={t("board.to")} value={stage} onChange={(e) => setStage(e.target.value)}>
          {choices.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </SelectField>
        {!back && <Blockers item={item} />}
        <TextArea name="note" label={back ? t("board.whyBack") : t("board.note")} required={back} maxLength={2000} />
        <div>
          <Button type="submit" kind="primary" busy={move.isPending} disabled={!stage || (!back && item.blockers.length > 0)}>
            {t("board.move")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Card({ project, item, onMove, onDrag }: { project: Project; item: Deliverable; onMove: ((item: Deliverable) => void) | undefined; onDrag: (id: string | null) => void }) {
  const { t } = useI18n();
  return (
    // Dragging is a shortcut. The Move button and the list do the same with a keyboard.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <li
      draggable={onMove !== undefined}
      onDragStart={(e) => {
        e.dataTransfer.setData("text/plain", item.id);
        e.dataTransfer.effectAllowed = "move";
        onDrag(item.id);
      }}
      onDragEnd={() => onDrag(null)}
      className={`grid gap-2 rounded-md border bg-surface p-3 ${item.overdue ? "border-danger" : "border-control"} ${onMove ? "md:cursor-grab" : ""}`}
    >
      <Link to={`/projects/${project.id}/items/${item.id}`} className="font-semibold" draggable={false}>
        {item.title}
      </Link>
      <p className="text-sm text-muted">{item.finished_at ? t("projects.done") : t("projects.dueOn", { day: dayIn(item.due_at, project.timezone, "en") })}</p>
      <Facts item={item} />
      {onMove && (
        <div>
          <Button aria-label={t("board.moveNamed", { name: item.title })} onClick={() => onMove(item)}>
            {t("board.move")}
          </Button>
        </div>
      )}
    </li>
  );
}

/** Stages side by side on a wide screen, and one after the other on a phone. */
export function Board({ project, onMove }: { project: Project; onMove: ((item: Deliverable) => void) | undefined }) {
  const { t } = useI18n();
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [ask, setAsk] = useState<{ item: Deliverable; to: string } | null>(null);
  const move = useMove(() => undefined);
  const drop = (stageId: string) => {
    const item = project.deliverables.find((d) => d.id === dragged);
    setDragged(null);
    setOver(null);
    if (!item || item.stage_id === stageId) return;
    const at = (id: string) => project.stages.findIndex((s) => s.id === id);
    if (at(stageId) < at(item.stage_id)) setAsk({ item, to: stageId });
    else move.go(item, stageId);
  };
  return (
    <div className="grid gap-3">
      <ErrorNotice error={move.error} />
      {onMove && <p className="hidden text-muted md:block">{t("board.help")}</p>}
      <div
        // Wide content needs a scrollbar that the keyboard can reach.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label={t("projects.board")}
        className="grid gap-4 md:auto-cols-[minmax(14rem,1fr)] md:grid-flow-col md:overflow-x-auto md:pb-3"
      >
        {project.stages.map((s) => {
          const items = project.deliverables.filter((d) => d.stage_id === s.id);
          return (
            // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
            <section
              key={s.id}
              aria-labelledby={`stage-${s.id}`}
              onDragOver={(e) => {
                if (!dragged) return;
                e.preventDefault();
                setOver(s.id);
              }}
              onDrop={(e) => {
                e.preventDefault();
                drop(s.id);
              }}
              className={`grid content-start gap-3 border-t-4 pt-2 ${over === s.id && dragged ? "border-accent bg-surface" : "border-line"}`}
            >
              <div>
                <h2 id={`stage-${s.id}`} className="text-base">
                  {s.title}
                </h2>
                <p className="text-sm text-muted">
                  {t("stages.lasts", { n: s.days })}
                  {s.gate !== "none" && `, ${t(s.gate === "client" ? "gate.client" : "gate.release")}`}
                </p>
              </div>
              {items.length > 0 ? (
                <ul className="grid gap-3">
                  {items.map((d) => (
                    <Card key={d.id} project={project} item={d} onMove={onMove} onDrag={setDragged} />
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">{t("board.empty")}</p>
              )}
            </section>
          );
        })}
      </div>
      {ask && <MoveDialog project={project} item={ask.item} to={ask.to} onClose={() => setAsk(null)} />}
    </div>
  );
}
