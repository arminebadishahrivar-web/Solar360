'use client';

import {
  Area, AreaChart, CartesianGrid, ComposedChart, Legend, Line, LineChart,
  ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip,
  XAxis, YAxis, ZAxis,
} from 'recharts';
import { ReactNode } from 'react';

const AXIS = { fill: 'var(--text-tertiary)', fontSize: 11 };
const GRID = 'var(--border)';

/** Shared tooltip. Values take the text ink, never the series colour -- the
    swatch beside each row carries identity. */
function Tip({ active, payload, label, unit = 'W', digits = 0 }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="card px-3 py-2 text-xs shadow-lg" style={{ background: 'var(--surface-1)' }}>
      <div className="font-medium mb-1">{label}</div>
      {payload.map((p: any) => (
        <div key={p.dataKey} className="flex items-center gap-2 tnum">
          <span aria-hidden className="w-2 h-2 rounded-full shrink-0"
                style={{ background: p.stroke || p.fill }} />
          <span style={{ color: 'var(--text-secondary)' }}>{p.name}</span>
          <span className="ml-auto font-medium">
            {p.value === null || p.value === undefined
              ? '—' : `${Number(p.value).toFixed(digits)} ${unit}`}
          </span>
        </div>
      ))}
    </div>
  );
}

export type Series = { key: string; name: string; color: string; dashed?: boolean };

export function TimeSeries({ data, series, unit = 'W', height = 260,
                            xKey = 'label', digits = 0, refLines = [] }: {
  data: Record<string, unknown>[]; series: Series[]; unit?: string;
  height?: number; xKey?: string; digits?: number;
  refLines?: { y: number; label: string; color?: string }[];
}) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 4 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="2 4" vertical={false} />
          <XAxis dataKey={xKey} tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }}
                 minTickGap={40} />
          <YAxis tick={AXIS} tickLine={false} axisLine={false} width={48}
                 tickFormatter={(v) => `${v}`} />
          <Tooltip content={<Tip unit={unit} digits={digits} />}
                   cursor={{ stroke: 'var(--text-tertiary)', strokeDasharray: '3 3' }} />
          {series.length > 1 && (
            <Legend wrapperStyle={{ fontSize: 11, color: 'var(--text-secondary)' }}
                    iconType="plainline" />
          )}
          {refLines.map((r) => (
            <ReferenceLine key={r.label} y={r.y}
                           stroke={r.color || 'var(--text-tertiary)'}
                           strokeDasharray="4 4"
                           label={{ value: r.label, position: 'insideTopLeft',
                                    fill: 'var(--text-tertiary)', fontSize: 10 }} />
          ))}
          {series.map((s) => (
            <Line key={s.key} type="monotone" dataKey={s.key} name={s.name}
                  stroke={s.color} strokeWidth={2} dot={false}
                  strokeDasharray={s.dashed ? '5 4' : undefined}
                  connectNulls={false} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Actual output against capability, with the shortfall shaded.
    The gap IS the message, so it gets the fill and the lines stay thin. */
export function CapabilityChart({ data, height = 280 }: {
  data: Record<string, unknown>[]; height?: number;
}) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 4 }}>
          <defs>
            <linearGradient id="gap" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--series-pv)" stopOpacity={0.22} />
              <stop offset="100%" stopColor="var(--series-pv)" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={GRID} strokeDasharray="2 4" vertical={false} />
          <XAxis dataKey="label" tick={AXIS} tickLine={false}
                 axisLine={{ stroke: GRID }} minTickGap={40} />
          <YAxis tick={AXIS} tickLine={false} axisLine={false} width={48} />
          <Tooltip content={<Tip unit="W" />} />
          <Legend wrapperStyle={{ fontSize: 11 }} iconType="plainline" />
          <Area type="monotone" dataKey="capability_w" name="Array capability"
                stroke="var(--series-pv)" strokeWidth={1.5} strokeDasharray="5 4"
                fill="url(#gap)" isAnimationActive={false} />
          <Line type="monotone" dataKey="pv_w" name="Actual PV"
                stroke="var(--series-pv)" strokeWidth={2} dot={false}
                isAnimationActive={false} />
          <Line type="monotone" dataKey="load_w" name="Load"
                stroke="var(--series-load)" strokeWidth={2} dot={false}
                isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Battery voltage against battery power.
    This is the plot that shows whether a bank accepts charge: a healthy one
    climbs with current, a failing one sits at the same voltage whatever you
    push into it. */
export function AcceptanceChart({ points, height = 300 }: {
  points: { bat_w: number | null; bat_v: number | null; soc: number | null }[];
  height?: number;
}) {
  const data = points.filter((p) => p.bat_v !== null && p.bat_w !== null);
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 8, right: 16, bottom: 20, left: 4 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="2 4" />
          <XAxis type="number" dataKey="bat_w" name="Battery power" unit=" W"
                 tick={AXIS} tickLine={false} axisLine={{ stroke: GRID }}
                 label={{ value: 'charging  ←  battery power  →  discharging',
                          position: 'insideBottom', offset: -12,
                          fill: 'var(--text-tertiary)', fontSize: 10 }} />
          <YAxis type="number" dataKey="bat_v" name="Voltage" unit=" V"
                 domain={['dataMin - 0.5', 'dataMax + 0.5']} width={52}
                 tick={AXIS} tickLine={false} axisLine={false} />
          <ZAxis range={[14, 14]} />
          <Tooltip content={<Tip unit="" digits={2} />}
                   cursor={{ strokeDasharray: '3 3' }} />
          <ReferenceLine y={50.92} stroke="var(--text-tertiary)" strokeDasharray="4 4"
                         label={{ value: 'full at rest · 50.9 V',
                                  position: 'insideTopRight',
                                  fill: 'var(--text-tertiary)', fontSize: 10 }} />
          <ReferenceLine x={0} stroke="var(--border)" />
          <Scatter data={data} fill="var(--series-battery)"
                   fillOpacity={0.55} isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

export function BarRow({ label, pct, color, caption }: {
  label: string; pct: number | null; color: string; caption?: string;
}) {
  const v = pct ?? 0;
  return (
    <div className="flex items-center gap-3 py-1.5">
      <span className="text-xs w-28 shrink-0" style={{ color: 'var(--text-secondary)' }}>
        {label}
      </span>
      <div className="flex-1 h-2.5 rounded-full min-w-0"
           style={{ background: 'var(--surface-2)' }}>
        <div className="h-full rounded-full"
             style={{ width: `${Math.min(100, Math.max(0, v))}%`, background: color }} />
      </div>
      <span className="text-xs tnum w-14 text-right font-medium">
        {pct === null ? '—' : `${v.toFixed(1)}%`}
      </span>
      {caption && (
        <span className="text-xs w-20 text-right hidden sm:block"
              style={{ color: 'var(--text-tertiary)' }}>
          {caption}
        </span>
      )}
    </div>
  );
}

export function HourHeat({ data }: { data: { hour: number; grid_w: number }[] }) {
  const max = Math.max(1, ...data.map((d) => d.grid_w));
  return (
    <div className="flex gap-[2px] items-end" style={{ height: 120 }}>
      {data.map((d) => (
        <div key={d.hour} className="flex-1 flex flex-col justify-end items-center gap-1"
             title={`${String(d.hour).padStart(2, '0')}:00 — ${Math.round(d.grid_w)} W`}>
          <div className="w-full rounded-t-[3px]"
               style={{ height: `${(d.grid_w / max) * 96}px`,
                        background: 'var(--series-grid)',
                        opacity: 0.35 + 0.65 * (d.grid_w / max) }} />
          {d.hour % 3 === 0 && (
            <span className="text-[9px] tnum" style={{ color: 'var(--text-tertiary)' }}>
              {d.hour}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

export function ChartFrame({ children }: { children: ReactNode }) {
  return <div className="min-w-0">{children}</div>;
}
