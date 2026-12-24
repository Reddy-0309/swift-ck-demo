import type { Schemas } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { month } from "@/lib/format";

const WIDTH = 640;
const HEIGHT = 200;
const LEFT = 8;
const TOP = 24;
const BOTTOM = 172;

/** One figure over twelve months. The table below holds every value, for those who cannot see the line. */
export function Trend({ kpi }: { kpi: Schemas["KpiResult"] }) {
  const { t, language } = useI18n();
  const values = kpi.values;
  const at = (iso: string) => Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7));
  const first = values[0];
  const last = values.at(-1);
  if (!first || !last) return <p>{t("impact.noValues")}</p>;
  const low = Math.min(0, ...values.map((v) => v.value));
  const high = Math.max(0, ...values.map((v) => v.value)) || 1;
  const span = Math.max(1, at(last.month) - at(first.month));
  const step = (WIDTH - 2 * LEFT) / span;
  const x = (iso: string) => LEFT + (at(iso) - at(first.month)) * step;
  const y = (value: number) => BOTTOM - ((value - low) / (high - low)) * (BOTTOM - TOP);
  // A month without a value breaks the line. Nobody measured it, so nothing is drawn.
  const path = values.map((v, i) => `${i > 0 && at(v.month) - at(values[i - 1]?.month ?? v.month) === 1 ? "L" : "M"}${x(v.month)} ${y(v.value)}`).join("");
  const said = (v: { month: string; value: number }) => `${month(v.month, language)}: ${v.value} ${kpi.unit}`;
  return (
    <figure className="grid gap-2">
      <figcaption>
        <strong>{kpi.name}</strong> <span className="text-muted">{t(`kpi.better.${kpi.better}`)}</span>
      </figcaption>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="w-full max-w-2xl" aria-hidden="true" direction="ltr">
        <line x1={LEFT} x2={WIDTH - LEFT} y1={y(0)} y2={y(0)} stroke="var(--line)" />
        <path d={path} fill="none" stroke="var(--mandatory)" strokeWidth="2" strokeLinejoin="round" />
        {values.map((v) => (
          <g key={v.month} className="group">
            <circle cx={x(v.month)} cy={y(v.value)} r="4.5" fill="var(--mandatory)" stroke="var(--surface)" strokeWidth="2" />
            <rect x={x(v.month) - Math.min(step, 60) / 2} y="0" width={Math.min(step, 60)} height={HEIGHT} fill="transparent">
              <title>{said(v)}</title>
            </rect>
          </g>
        ))}
        {[first, ...(last === first ? [] : [last])].map((v, i) => (
          <g key={v.month} fill="var(--ink)" fontSize="14" textAnchor={i === 0 ? "start" : "end"}>
            <text x={i === 0 ? LEFT : WIDTH - LEFT} y={Math.max(14, y(v.value) - 10)} fontWeight="600">
              {v.value} {kpi.unit}
            </text>
            <text x={i === 0 ? LEFT : WIDTH - LEFT} y={HEIGHT - 6} fill="var(--muted)">
              {month(v.month, language)}
            </text>
          </g>
        ))}
      </svg>
      <details>
        <summary className="min-h-11 content-center font-semibold">{t("impact.everyValue")}</summary>
        <ul className="columns-2 sm:columns-3">
          {values.map((v) => (
            <li key={v.month}>{said(v)}</li>
          ))}
        </ul>
      </details>
    </figure>
  );
}
