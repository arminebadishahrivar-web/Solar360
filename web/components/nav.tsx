'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { useApi } from '@/lib/api';

const LINKS = [
  { href: '/',            label: 'Live' },
  { href: '/capability',  label: 'Capability' },
  { href: '/battery',     label: 'Battery' },
  { href: '/grid',        label: 'Grid & outages' },
  { href: '/peaks',       label: 'Peaks' },
  { href: '/trends',      label: 'Trends' },
  { href: '/settings',    label: 'Settings' },
];

type Health = {
  ok: boolean; samples: number; age_s: number | null;
  active_source: string | null; stale: boolean;
};

export default function Nav() {
  const path = usePathname();
  const { data: health } = useApi<Health>('/api/health', 30000);
  const { data: alerts } = useApi<{ alerts: unknown[] }>('/api/alerts', 30000);
  const [theme, setTheme] = useState<'system' | 'light' | 'dark'>('system');

  useEffect(() => {
    try {
      const saved = localStorage.getItem('solar360-theme');
      if (saved === 'light' || saved === 'dark') setTheme(saved);
    } catch { /* private window, blocked storage: stay on system */ }
  }, []);

  useEffect(() => {
    const el = document.documentElement;
    if (theme === 'system') el.removeAttribute('data-theme');
    else el.setAttribute('data-theme', theme);
    try { localStorage.setItem('solar360-theme', theme); } catch { /* ignore */ }
  }, [theme]);

  const open = alerts?.alerts?.length ?? 0;

  return (
    <header className="sticky top-0 z-20 backdrop-blur"
            style={{ background: 'color-mix(in srgb, var(--surface-0) 88%, transparent)',
                     borderBottom: '1px solid var(--border)' }}>
      <div className="mx-auto w-full max-w-[1400px] px-4 sm:px-6">
        <div className="flex items-center gap-4 h-14">
          <Link href="/" className="font-semibold tracking-tight shrink-0">
            Solar<span style={{ color: 'var(--series-pv)' }}>360</span>
          </Link>

          <nav className="flex gap-0.5 overflow-x-auto flex-1 min-w-0"
               aria-label="Views">
            {LINKS.map((l) => {
              const active = path === l.href;
              return (
                <Link key={l.href} href={l.href}
                      aria-current={active ? 'page' : undefined}
                      className="text-sm px-2.5 py-1.5 rounded-md whitespace-nowrap transition-colors"
                      style={{
                        color: active ? 'var(--text-primary)' : 'var(--text-secondary)',
                        background: active ? 'var(--surface-2)' : 'transparent',
                        fontWeight: active ? 600 : 400,
                      }}>
                  {l.label}
                  {l.href === '/settings' && open > 0 && (
                    <span className="ml-1.5 tnum text-[10px] px-1.5 py-0.5 rounded-full"
                          style={{ background: 'var(--critical)', color: '#fff' }}>
                      {open}
                    </span>
                  )}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-3 shrink-0">
            <span className="hidden md:flex items-center gap-1.5 text-xs"
                  style={{ color: 'var(--text-secondary)' }}>
              <span aria-hidden className="w-1.5 h-1.5 rounded-full"
                    style={{ background: !health ? 'var(--text-tertiary)'
                                       : health.stale ? 'var(--warning)' : 'var(--good)' }} />
              {!health ? 'connecting' :
                health.stale ? 'data is stale' : (health.active_source ?? 'no source')}
            </span>
            <button onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
                    className="text-xs px-2 py-1 rounded-md"
                    style={{ color: 'var(--text-secondary)',
                             border: '1px solid var(--border)' }}
                    aria-label="Switch between light and dark">
              {theme === 'dark' ? 'Light' : 'Dark'}
            </button>
          </div>
        </div>
      </div>
    </header>
  );
}
