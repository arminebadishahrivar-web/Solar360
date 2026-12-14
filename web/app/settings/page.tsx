'use client';

import { Card, DataTable, Empty, ErrorBox, Loading, Note, Pill, Stat } from '@/components/ui';
import { useApi } from '@/lib/api';

type Setting = { program: string; value: number; ts: string };
type Alert = {
  id: number; ts: string; severity: string; code: string;
  message: string; value: number | null; threshold: number | null;
};

const LABELS: Record<string, string> = {
  P01_mode: 'P01 — output source priority',
  P11_max_ac_chg: 'P11 — max grid charge current',
  P12_back_to_grid: 'P12 — hand load to grid at',
  P13_back_to_bat: 'P13 — take load back at',
  P14_chg_source: 'P14 — charge source priority',
};

const tone = (s: string) =>
  s === 'critical' ? 'critical' : s === 'warn' ? 'warn' : 'muted';

export default function SettingsPage() {
  const { data: s, error: e1, loading: l1 } =
    useApi<{ current: Setting[]; history: Setting[]; note: string | null }>(
      '/api/settings', 120000);
  const { data: a, error: e2, reload } =
    useApi<{ alerts: Alert[] }>('/api/alerts?include_acked=false', 60000);

  const ack = async (id: number) => {
    await fetch(`/api/alerts/${id}/ack`, { method: 'POST' });
    reload();
  };

  if (e1 || e2) return <ErrorBox message={e1 || e2 || 'unknown'} />;
  if (l1) return <Loading what="settings" />;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Settings and alerts</h1>
        <p className="text-sm mt-1 max-w-prose leading-relaxed"
           style={{ color: 'var(--text-secondary)' }}>
          Program values read back from the inverter itself, so a change in
          behaviour can be matched to a change in configuration instead of
          guessed at from memory.
        </p>
      </div>

      <Card title="Open alerts"
            right={a?.alerts?.length
              ? <Pill tone="critical">{a.alerts.length} open</Pill>
              : <Pill tone="good">all clear</Pill>}>
        {!a?.alerts?.length ? (
          <p className="text-sm py-4 text-center" style={{ color: 'var(--text-secondary)' }}>
            Nothing to report.
          </p>
        ) : (
          <ul className="space-y-2">
            {a.alerts.map((x) => (
              <li key={x.id} className="flex items-start gap-3 py-2"
                  style={{ borderBottom: '1px solid var(--border)' }}>
                <Pill tone={tone(x.severity) as 'critical' | 'warn' | 'muted'}>
                  {x.severity}
                </Pill>
                <div className="flex-1 min-w-0">
                  <p className="text-sm leading-relaxed">{x.message}</p>
                  <p className="text-xs mt-0.5 tnum" style={{ color: 'var(--text-tertiary)' }}>
                    {new Date(x.ts).toLocaleString()}
                    {x.value !== null && ` · measured ${x.value}`}
                    {x.threshold !== null && ` · limit ${x.threshold}`}
                  </p>
                </div>
                <button onClick={() => ack(x.id)}
                        className="text-xs px-2 py-1 rounded-md shrink-0"
                        style={{ border: '1px solid var(--border)',
                                 color: 'var(--text-secondary)' }}>
                  Dismiss
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Inverter programs">
        {!s?.current?.length ? (
          <Empty title="No program values available">{s?.note}</Empty>
        ) : (
          <>
            <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
              {s.current.map((x) => (
                <Stat key={x.program} label={LABELS[x.program] ?? x.program}
                      value={String(x.value)}
                      sub={`read ${new Date(x.ts).toLocaleString()}`} />
              ))}
            </div>
            <Note>
              Program register addresses move between firmware builds, so each
              one is treated as unverified until it reads back the value shown
              on the front panel. Run <code>tools/probe_write.py</code> to
              confirm them before trusting anything here, and before enabling
              writes.
            </Note>
          </>
        )}
      </Card>

      {!!s?.history?.length && (
        <Card title="Change history"
              hint="Every program value the system has read, so a behaviour change can be tied to a setting change.">
          <DataTable columns={['When', 'Program', 'Value']}
                     rows={s.history.map((h) => [
                       new Date(h.ts).toLocaleString(),
                       LABELS[h.program] ?? h.program, h.value])} />
        </Card>
      )}

      <Card title="Alert thresholds">
        <div className="text-sm leading-relaxed space-y-2 max-w-prose"
             style={{ color: 'var(--text-secondary)' }}>
          <p>
            The per-battery limits matter more than the string limits on a
            mismatched pack. The inverter only ever reports the string total, so
            two batteries running well above their safe voltage can hide inside
            a total that looks perfectly normal.
          </p>
          <p>
            Thresholds live in <code>collector/detectors.py</code> under{' '}
            <code>AlertDetector</code>. The defaults assume four 12 V batteries
            in series.
          </p>
        </div>
      </Card>
    </div>
  );
}
