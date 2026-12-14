'use client';

import { ReactNode } from 'react';

export const SERIES = {
  pv:      'var(--series-pv)',
  load:    'var(--series-load)',
  grid:    'var(--series-grid)',
  battery: 'var(--series-battery)',
  muted:   'var(--series-muted)',
} as const;

export function Card({ title, hint, right, children, className = '' }: {
  title?: string; hint?: string; right?: ReactNode;
  children: ReactNode; className?: string;
}) {
  return (
    <section className={`card p-4 min-w-0 ${className}`}>
      {(title || right) && (
        <header className="flex items-start justify-between gap-3 mb-3">
          <div className="min-w-0">
            {title && <h2 className="text-sm font-semibold">{title}</h2>}
            {hint && (
              <p className="text-xs mt-0.5" style={{ color: 'var(--text-secondary)' }}>
                {hint}
              </p>
            )}
          </div>
          {right}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, accent, emphasis = false }: {
  label: string; value: string; sub?: string; accent?: string; emphasis?: boolean;
}) {
  return (
    <div className="card p-3 min-w-0">
      <div className="flex items-center gap-1.5">
        {accent && (
          <span aria-hidden className="inline-block w-2 h-2 rounded-full shrink-0"
                style={{ background: accent }} />
        )}
        <span className="eyebrow truncate">{label}</span>
      </div>
      <div className={`tnum mt-1 ${emphasis ? 'text-3xl' : 'text-2xl'} font-semibold`}>
        {value}
      </div>
      {sub && (
        <div className="text-xs mt-0.5" style={{ color: 'var(--text-secondary)' }}>
          {sub}
        </div>
      )}
    </div>
  );
}

/** A short explanation of what a number means or why it may mislead.
    Used wherever a reading is easy to misread -- which on this system is
    most of the battery page. */
export function Note({ children }: { children: ReactNode }) {
  return (
    <p className="text-xs leading-relaxed mt-3 pt-3"
       style={{ color: 'var(--text-secondary)', borderTop: '1px solid var(--border)' }}>
      {children}
    </p>
  );
}

export function Pill({ tone = 'muted', children }: {
  tone?: 'good' | 'warn' | 'critical' | 'muted'; children: ReactNode;
}) {
  const bg = { good: 'var(--good)', warn: 'var(--warning)',
               critical: 'var(--critical)', muted: 'var(--text-tertiary)' }[tone];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium px-2 py-0.5
                     rounded-full whitespace-nowrap"
          style={{ background: 'var(--surface-2)', color: 'var(--text-primary)' }}>
      <span aria-hidden className="w-1.5 h-1.5 rounded-full" style={{ background: bg }} />
      {children}
    </span>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="card p-8 text-center">
      <p className="font-medium">{title}</p>
      {children && (
        <p className="text-sm mt-2 max-w-prose mx-auto leading-relaxed"
           style={{ color: 'var(--text-secondary)' }}>
          {children}
        </p>
      )}
    </div>
  );
}

export function Loading({ what = 'data' }: { what?: string }) {
  return (
    <div className="card p-8 text-center text-sm" style={{ color: 'var(--text-secondary)' }}>
      Loading {what}…
    </div>
  );
}

export function ErrorBox({ message }: { message: string }) {
  return (
    <div className="card p-4">
      <p className="font-medium" style={{ color: 'var(--critical)' }}>
        Could not reach the API
      </p>
      <p className="text-sm mt-1" style={{ color: 'var(--text-secondary)' }}>
        {message}. Check that the api container is running and the database is up.
      </p>
    </div>
  );
}

/** Table view of whatever a chart is showing.
    Not decoration: several series colours sit below 3:1 contrast on the light
    surface, and the accessibility rule for that is an accessible alternative
    to colour. This is it. */
export function DataTable({ columns, rows }: {
  columns: string[]; rows: (string | number | null)[][];
}) {
  return (
    <div className="overflow-x-auto -mx-1 px-1">
      <table className="w-full text-xs tnum border-collapse">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c} className="text-left font-semibold py-1.5 pr-4 whitespace-nowrap"
                  style={{ color: 'var(--text-secondary)',
                           borderBottom: '1px solid var(--border)' }}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((cell, j) => (
                <td key={j} className="py-1.5 pr-4 whitespace-nowrap"
                    style={{ borderBottom: '1px solid var(--border)' }}>
                  {cell ?? '—'}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Toggle({ options, value, onChange, label }: {
  options: { value: string; label: string }[];
  value: string; onChange: (v: string) => void; label: string;
}) {
  return (
    <div role="group" aria-label={label} className="flex gap-1 shrink-0">
      {options.map((o) => (
        <button key={o.value} onClick={() => onChange(o.value)}
                aria-pressed={value === o.value}
                className="text-xs px-2 py-1 rounded-md transition-colors"
                style={{
                  background: value === o.value ? 'var(--surface-2)' : 'transparent',
                  color: value === o.value ? 'var(--text-primary)' : 'var(--text-secondary)',
                  border: `1px solid ${value === o.value ? 'var(--border)' : 'transparent'}`,
                }}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
