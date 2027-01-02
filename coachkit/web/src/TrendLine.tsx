/**
 * TrendLine -- one measure over time, as a thin line.
 *
 * A single series, so no legend: the title names it. The sentence above the line says
 * what changed, so nobody has to read the shape to get the answer, and it is also the
 * chart's accessible name. Hovering or touching shows the nearest point; every point is
 * also in a table that opens beneath, for keyboard and screen-reader use.
 */
import { useId, useState, type PointerEvent } from 'react';

import { locale, t } from '@montymi/designkit';

/** One reading of the measure: when (seconds) and how much. */
export interface Point {
  at: number;
  value: number;
}

const WIDTH = 320;
const HEIGHT = 88;
const PAD = 6;

interface TrendLineProps {
  title: string;
  summary: string;
  points: Point[];
  format: (value: number) => string;
}

function day(at: number): string {
  return new Date(at * 1000).toLocaleDateString(locale(), { month: 'short', day: 'numeric' });
}

export function TrendLine({ title, summary, points, format }: TrendLineProps) {
  const [hovered, setHovered] = useState<number | null>(null);
  const tableId = useId();
  if (points.length < 2) {
    return (
      <div className="flex flex-col gap-1">
        <h4 className="text-xs font-medium text-muted">{title}</h4>
        <p className="text-xs text-muted">{summary}</p>
      </div>
    );
  }
  const values = points.map((point) => point.value);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const spread = high - low || 1;
  const x = (index: number): number => PAD + (index / (points.length - 1)) * (WIDTH - 2 * PAD);
  const y = (value: number): number => HEIGHT - PAD - ((value - low) / spread) * (HEIGHT - 2 * PAD);
  const path = points.map((point, index) => `${x(index)},${y(point.value)}`).join(' ');

  const nearest = (event: PointerEvent<SVGSVGElement>): void => {
    const box = event.currentTarget.getBoundingClientRect();
    const ratio = (event.clientX - box.left) / box.width;
    setHovered(Math.round(Math.min(1, Math.max(0, ratio)) * (points.length - 1)));
  };
  const shown = hovered === null ? null : points[hovered];

  return (
    <div className="flex flex-col gap-1">
      <h4 className="text-xs font-medium text-muted">{title}</h4>
      <p className="text-xs text-ink-soft">{summary}</p>
      <div className="relative">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          // Stretched to the column, so a wide screen gets a wide line; strokes keep their width.
          preserveAspectRatio="none"
          className="h-[88px] w-full touch-none"
          role="img"
          aria-label={`${title}. ${summary}`}
          onPointerMove={nearest}
          onPointerDown={nearest}
          onPointerLeave={() => setHovered(null)}
        >
          <line
            x1={PAD}
            x2={WIDTH - PAD}
            y1={HEIGHT - PAD}
            y2={HEIGHT - PAD}
            className="stroke-ink/10"
            strokeWidth={1}
            vectorEffect="non-scaling-stroke"
          />
          <polyline
            points={path}
            fill="none"
            className="stroke-accent"
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
          {shown && hovered !== null && (
            <line
              x1={x(hovered)}
              x2={x(hovered)}
              y1={PAD}
              y2={HEIGHT - PAD}
              className="stroke-ink/20"
              strokeWidth={1}
              vectorEffect="non-scaling-stroke"
            />
          )}
        </svg>
        {/* The dot is drawn outside the stretched drawing, so it stays round. */}
        {shown && hovered !== null && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-accent ring-2 ring-surface"
            style={{
              left: `${(x(hovered) / WIDTH) * 100}%`,
              top: `${(y(shown.value) / HEIGHT) * 88}px`,
            }}
          />
        )}
        {shown && hovered !== null && (
          <p
            aria-hidden="true"
            className="pointer-events-none absolute top-0 rounded bg-surface px-2 py-1 text-xs tabular-nums text-ink shadow-lg ring-1 ring-ink/10"
            style={{
              left: `${(x(hovered) / WIDTH) * 100}%`,
              transform: hovered > points.length / 2 ? 'translateX(-100%)' : undefined,
            }}
          >
            {day(shown.at)}: {format(shown.value)}
          </p>
        )}
      </div>
      <details className="text-xs text-muted">
        <summary className="cursor-pointer select-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
          {t('Show as a table')}
        </summary>
        <table id={tableId} className="mt-1 w-full tabular-nums">
          <thead>
            <tr>
              <th scope="col" className="text-left font-normal">
                {t('Date')}
              </th>
              <th scope="col" className="text-right font-normal">
                {title}
              </th>
            </tr>
          </thead>
          <tbody>
            {points.map((point, index) => (
              <tr key={`${point.at}-${index}`}>
                <td>{day(point.at)}</td>
                <td className="text-right text-ink-soft">{format(point.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

export default TrendLine;
