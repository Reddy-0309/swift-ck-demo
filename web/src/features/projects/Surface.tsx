import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { useI18n } from "@/lib/i18n";
import type { Pin } from "./data";

export interface Spot {
  x: number;
  y: number;
}

const between = (n: number) => Math.min(1, Math.max(0, n));
const KEYS: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
// Pictures are not mirrored, so the surface always counts from the left edge.
const at = ({ x, y }: Spot) => ({ insetInlineStart: `${x * 100}%`, insetBlockStart: `${y * 100}%` });

/**
 * A page, a picture or a running build with pins on it. A place is a fraction of the width and the
 * height, so a pin stays on the same thing at every size. The new pin is a button that the arrow
 * keys move, and a click on the picture puts it there.
 */
export function Surface({ children, pins, numbers, chosen, onChoose, spot, onSpot, cover = false }: {
  children: ReactNode;
  pins: Pin[];
  numbers: Map<string, number>;
  chosen: string | null;
  onChoose: (id: string) => void;
  spot: Spot | null;
  onSpot: ((spot: Spot) => void) | null;
  /** Something that can be operated lies below, so it is covered only while a place is chosen. */
  cover?: boolean;
}) {
  const { t } = useI18n();
  const box = useRef<HTMLDivElement>(null);
  const key = (e: KeyboardEvent) => {
    const step = KEYS[e.key];
    if (!step || !spot || !onSpot) return;
    e.preventDefault();
    const size = e.shiftKey ? 0.1 : 0.01;
    onSpot({ x: between(spot.x + step[0] * size), y: between(spot.y + step[1] * size) });
  };
  return (
    <div ref={box} dir="ltr" className="relative border border-control bg-surface">
      {children}
      {onSpot && (!cover || spot) && (
        // The keyboard has its own way: the pin itself. See `key` above.
        // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
        <div
          data-testid="surface"
          className="absolute inset-0 cursor-crosshair"
          onClick={(e) => {
            const r = box.current?.getBoundingClientRect();
            if (r?.width && r.height) onSpot({ x: between((e.clientX - r.left) / r.width), y: between((e.clientY - r.top) / r.height) });
          }}
        />
      )}
      {pins.map((p) => {
        const { x, y } = p.anchor;
        if (x == null || y == null) return null;
        const n = numbers.get(p.id) ?? 0;
        return (
          <button
            key={p.id}
            type="button"
            aria-label={t("review.pin", { n, text: p.body.slice(0, 80) })}
            aria-pressed={chosen === p.id}
            onClick={() => onChoose(p.id)}
            style={at({ x, y })}
            className="absolute grid size-11 -translate-x-1/2 -translate-y-1/2 place-items-center"
          >
            <span className={`grid min-w-7 place-items-center rounded-full border-2 border-white px-1 text-sm font-bold outline outline-ink ${chosen === p.id ? "bg-warning text-black" : "bg-brand text-white"}`}>
              {n}
            </span>
          </button>
        );
      })}
      {spot && onSpot && (
        <button
          type="button"
          aria-label={t("review.place", { x: Math.round(spot.x * 100), y: Math.round(spot.y * 100) })}
          onKeyDown={key}
          style={at(spot)}
          className="absolute grid size-11 -translate-x-1/2 -translate-y-1/2 place-items-center"
        >
          <span aria-hidden className="grid size-7 place-items-center rounded-full border-2 border-black bg-warning font-bold text-black outline outline-white">
            +
          </span>
        </button>
      )}
    </div>
  );
}
