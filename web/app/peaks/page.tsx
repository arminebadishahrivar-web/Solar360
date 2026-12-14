'use client';

import { useMemo, useState } from 'react';
import { BarRow, TimeSeries } from '@/components/charts';
import { Card, DataTable, ErrorBox, Loading, Note, Pill, SERIES, Stat, Toggle } from '@/components/ui';
import { N, useApi, W } from '@/lib/api';

type Share = {
  from_w: number; to_w: number | null; samples: number; mean_load_w: number | null;
  battery_pct: number | null; pv_pct: number | null; grid_pct: number | null;
};

type Peaks = {
  share: Share[];
  duration_curve: { pct: number; w: number }[];
  events: { ts: string; load_w: number | null; pv_w: number | null;
            bat_w: number | null; grid_w: number | null; bat_v: number | null }[];
};

type Run = {
  p12_v: number; battery_kwh: number; grid_kwh: number;
  grid_avoided_kwh: number; transfers: number; min_soc: number;
  peak_carried_w: number; hours_on_battery: number;
};

type Replay = { r_mohm: number; r_measured: boolean; runs: Run[]; caveats: string[] };

export default function PeaksPage() {
  const [days, setDays] = useState('7');
  const [chargeA, setChargeA] = useState('1');
  const { data: peaks, error, loading } = useApi<Peaks>(`/api/peaks?days=${days}&top=15`, 120000);
  const { data: replay } = useApi<Replay>(
    `/api/replay?days=${days}&p12=50&p12=49&p12=48&ac_charge_a=${chargeA}`, 300000);

  const curve = useMemo(
    () => (peaks?.duration_curve ?? []).map((p) => ({ label: `${p.pct}%`, w: p.w })),
    [peaks]);

  if (error) return <ErrorBox message={error} />;
  if (loading || !peaks) return <Loading what="peak analysis" />;

  const base = replay?.runs?.[0];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Peaks and setpoint replay</h1>
          <p className="text-sm mt-1 max-w-prose leading-relaxed"
             style={{ color: 'var(--text-secondary)' }}>
            How big loads actually get served, and what a different transfer
            threshold would have done to the same recorded days.
          </p>
        </div>
        <Toggle label="Window" value={days} onChange={setDays}
                options={[{ value: '1', label: '1d' }, { value: '7', label: '7d' },
                          { value: '30', label: '30d' }]} />
      </div>

      <Card title="Setpoint replay"
            hint="Recorded load and solar, re-run against different back-to-grid thresholds."
            right={
              <div className="flex items-center gap-2">
                <span className="text-xs" style={{ color: 'var(--text-tertiary)' }}>
                  charge current
                </span>
                <Toggle label="AC charge current" value={chargeA} onChange={setChargeA}
                        options={[{ value: '1', label: '1 A' },
                                  { value: '2', label: '2 A' },
                                  { value: '5', label: '5 A' }]} />
              </div>
            }>
        {!replay ? <p className="text-sm py-6 text-center"
                      style={{ color: 'var(--text-secondary)' }}>Running…</p> : (
          <>
            <div className="flex items-center gap-2 mb-3">
              <Pill tone={replay.r_measured ? 'good' : 'warn'}>
                {replay.r_measured ? 'measured' : 'assumed'} {replay.r_mohm} mΩ
              </Pill>
              <span className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                bank internal resistance
              </span>
            </div>

            <DataTable
              columns={['P12', 'Battery supplied', 'Grid used', 'Grid avoided',
                        'Handovers', 'Lowest SOC', 'Hours on battery']}
              rows={replay.runs.map((r) => [
                `${r.p12_v.toFixed(1)} V`,
                `${r.battery_kwh.toFixed(2)} kWh`,
                `${r.grid_kwh.toFixed(2)} kWh`,
                r.p12_v === base?.p12_v ? 'baseline' : `${r.grid_avoided_kwh.toFixed(2)} kWh`,
                r.transfers,
                `${Math.round(r.min_soc * 100)}%`,
                `${r.hours_on_battery.toFixed(1)} h`,
              ])} />

            <div className="mt-4 space-y-1.5">
              {replay.caveats.map((c) => (
                <p key={c} className="text-xs leading-relaxed pl-3"
                   style={{ color: 'var(--text-secondary)',
                            borderLeft: '2px solid var(--border)' }}>
                  {c}
                </p>
              ))}
            </div>

            <Note>
              The handover count is the column to watch. A threshold that saves
              energy on paper but doubles the handovers is trading battery life
              for a few hundred watt-hours — and the pattern of the grid and the
              battery swapping back and forth all night is exactly what a
              too-narrow gap between the two thresholds produces.
            </Note>
          </>
        )}
      </Card>

      <Card title="Who carried each load band">
        <div className="space-y-1">
          {peaks.share.filter((s) => s.samples > 0).map((s) => (
            <div key={s.from_w} className="py-1">
              <div className="flex items-baseline justify-between gap-2 mb-0.5">
                <span className="text-xs font-medium">{s.from_w}–{s.to_w ?? '∞'} W</span>
                <span className="text-xs tnum" style={{ color: 'var(--text-tertiary)' }}>
                  {s.samples} samples
                </span>
              </div>
              <BarRow label="Battery" pct={s.battery_pct} color={SERIES.battery} />
              <BarRow label="Solar" pct={s.pv_pct} color={SERIES.pv} />
              <BarRow label="Grid" pct={s.grid_pct} color={SERIES.grid} />
            </div>
          ))}
        </div>
      </Card>

      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="Load duration curve"
              hint="What fraction of the time the load exceeded each level.">
          <TimeSeries data={curve} height={240} unit="W"
                      series={[{ key: 'w', name: 'Load', color: SERIES.load }]} />
        </Card>

        <Card title="Biggest load events">
          <DataTable columns={['Time', 'Load', 'Solar', 'Battery', 'Grid', 'Bank V']}
                     rows={peaks.events.map((e) => [
                       new Date(e.ts).toLocaleString(),
                       W(e.load_w), W(e.pv_w), W(e.bat_w), W(e.grid_w),
                       N(e.bat_v, 2, 'V')])} />
        </Card>
      </div>

      <Card title="Why replay beats a week of A/B testing">
        <p className="text-sm leading-relaxed max-w-prose"
           style={{ color: 'var(--text-secondary)' }}>
          Running one setting for a week and another the next week measures the
          weather. In winter, day-to-day variation in solar yield is close to
          half the daily mean, while a setpoint change moves a few tenths of a
          kilowatt-hour — separating those by comparing weekly totals would take
          months of data, not two weeks. Replaying both settings against the
          same recorded days removes the weather entirely, because both runs see
          identical conditions.
        </p>
      </Card>
    </div>
  );
}
