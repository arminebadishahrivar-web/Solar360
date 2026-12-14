'use client';

import { W } from '@/lib/api';
import { SERIES } from './ui';

type Props = {
  pv: number; load: number; grid: number; batt: number;
  pvToLoad: number; pvToBatt: number; battToLoad: number; gridToLoad: number;
};

/** Where the power is going, right now.
    Arrow thickness scales with the flow so the dominant path is visible at a
    glance; every arm also carries its number, so the figure never relies on
    thickness or colour alone. */
export default function Flow(p: Props) {
  const max = Math.max(1, p.pv, p.load, Math.abs(p.grid), Math.abs(p.batt));
  const w = (v: number) => 1.5 + 5.5 * Math.min(1, Math.abs(v) / max);
  const on = (v: number) => Math.abs(v) > 5;

  return (
    <figure className="min-w-0">
      <svg viewBox="0 0 400 240" className="w-full" style={{ maxWidth: '100%' }}
           role="img"
           aria-label={`Solar ${Math.round(p.pv)} watts, load ${Math.round(p.load)} watts, ` +
                       `grid ${Math.round(p.grid)} watts, battery ${Math.round(p.batt)} watts`}>
        {/* arms */}
        <g fill="none" strokeLinecap="round">
          <path d="M 80 52 L 200 110" stroke={SERIES.pv}
                strokeWidth={w(p.pvToLoad)} opacity={on(p.pvToLoad) ? 0.9 : 0.15} />
          <path d="M 80 52 L 80 188" stroke={SERIES.pv}
                strokeWidth={w(p.pvToBatt)} opacity={on(p.pvToBatt) ? 0.9 : 0.15} />
          <path d="M 80 188 L 200 130" stroke={SERIES.battery}
                strokeWidth={w(p.battToLoad)} opacity={on(p.battToLoad) ? 0.9 : 0.15} />
          <path d="M 320 52 L 200 110" stroke={SERIES.grid}
                strokeWidth={w(p.gridToLoad)} opacity={on(p.gridToLoad) ? 0.9 : 0.15} />
        </g>

        {/* nodes */}
        <Node x={80}  y={52}  label="Solar"   value={W(p.pv)}   color={SERIES.pv} />
        <Node x={320} y={52}  label="Grid"    value={W(p.grid)} color={SERIES.grid} />
        <Node x={80}  y={188} label="Battery" value={W(p.batt)} color={SERIES.battery}
              note={p.batt > 5 ? 'discharging' : p.batt < -5 ? 'charging' : 'idle'} />
        <Node x={275} y={150} label="House"   value={W(p.load)} color={SERIES.load} />
      </svg>
    </figure>
  );
}

function Node({ x, y, label, value, color, note }: {
  x: number; y: number; label: string; value: string; color: string; note?: string;
}) {
  return (
    <g>
      <circle cx={x} cy={y} r="27" fill="var(--surface-2)"
              stroke={color} strokeWidth="2" />
      <text x={x} y={y - 4} textAnchor="middle" fontSize="9"
            fill="var(--text-secondary)" style={{ letterSpacing: '0.04em' }}>
        {label.toUpperCase()}
      </text>
      <text x={x} y={y + 9} textAnchor="middle" fontSize="11" fontWeight="600"
            fill="var(--text-primary)"
            style={{ fontVariantNumeric: 'tabular-nums' }}>
        {value}
      </text>
      {note && (
        <text x={x} y={y + 42} textAnchor="middle" fontSize="9"
              fill="var(--text-tertiary)">
          {note}
        </text>
      )}
    </g>
  );
}
