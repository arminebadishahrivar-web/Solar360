'use client';

import { useState } from 'react';
import { AcceptanceChart, BarRow, TimeSeries } from '@/components/charts';
import { Card, DataTable, ErrorBox, Loading, Note, Pill, SERIES, Stat, Toggle } from '@/components/ui';
import { day, N, useApi } from '@/lib/api';

type Share = {
  from_w: number; to_w: number | null; samples: number;
  mean_load_w: number | null; battery_pct: number | null;
  pv_pct: number | null; grid_pct: number | null;
};

type Resp = {
  acceptance: { ts: string; bat_v: number | null; bat_w: number | null;
                soc: number | null }[];
  resistance: { r_mohm: number | null; n: number; spread: number | null;
                p16?: number; p84?: number; note: string | null };
  share: Share[];
  dawn_ocv: { day: string; bat_v_dawn: number }[];
  note: string;
};

export default function BatteryPage() {
  const [days, setDays] = useState('7');
  const { data, error, loading } = useApi<Resp>(`/api/battery?days=${days}`, 120000);
  const [view, setView] = useState('chart');

  if (error) return <ErrorBox message={error} />;
  if (loading || !data) return <Loading what="battery analysis" />;

  const r = data.resistance;
  const dawn = data.dawn_ocv.map((d) => ({ label: day(d.day), bat_v_dawn: d.bat_v_dawn }));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Battery health</h1>
          <p className="text-sm mt-1 max-w-prose leading-relaxed"
             style={{ color: 'var(--text-secondary)' }}>
            Almost every confusing symptom on a lead-acid bank comes from one
            line: terminal voltage is open-circuit voltage minus current times
            resistance. These views separate the three things that get
            conflated — charging setpoints, mode thresholds and actual charge.
          </p>
        </div>
        <Toggle label="Window" value={days} onChange={setDays}
                options={[{ value: '1', label: '1d' }, { value: '7', label: '7d' },
                          { value: '30', label: '30d' }]} />
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Internal resistance"
              value={r.r_mohm === null ? '—' : `${r.r_mohm} mΩ`}
              sub={r.n ? `${r.n} load steps` : 'needs sub-minute data'} emphasis />
        <Stat label="Spread"
              value={r.spread === null ? '—' : `± ${r.spread} mΩ`}
              sub={r.p16 && r.p84 ? `${r.p16}–${r.p84} mΩ` : undefined} />
        <Stat label="Last dawn resting voltage"
              value={dawn.length ? N(dawn[dawn.length - 1].bat_v_dawn, 2, 'V') : '—'}
              sub="the only honest reading" />
        <Stat label="Full at rest" value="50.9 V" sub="not the 54 V while charging" />
      </div>

      {r.note && (
        <Card>
          <div className="flex items-start gap-3">
            <Pill tone="muted">No measurement</Pill>
            <p className="text-sm leading-relaxed flex-1 min-w-0"
               style={{ color: 'var(--text-secondary)' }}>
              {r.note} A load step has to be caught within a second or two: after
              that, surface charge starts collapsing and the voltage drop looks
              like resistance when it is not. At five-minute sampling the step is
              averaged away entirely.
            </p>
          </div>
        </Card>
      )}

      <Card title="Charge acceptance"
            hint="Voltage against battery power. A healthy bank climbs as you push current in."
            right={<Toggle label="View" value={view} onChange={setView}
                           options={[{ value: 'chart', label: 'Chart' },
                                     { value: 'table', label: 'Table' }]} />}>
        {view === 'chart'
          ? <AcceptanceChart points={data.acceptance} height={320} />
          : <DataTable columns={['Time', 'Bank V', 'Battery W']}
                       rows={data.acceptance.slice(-60).reverse().map((p) => [
                         new Date(p.ts).toLocaleString(), p.bat_v, p.bat_w])} />}
        <Note>
          A bank that sits at the same voltage no matter how much current goes in
          is not accepting charge. On a series string the healthy batteries carry
          the voltage to the setpoint and the charger tapers off, so the lagging
          ones never finish — the string total looks fine while half the pack
          stays empty. The inverter only reports that total, so confirming it
          needs a multimeter on each battery.
        </Note>
      </Card>

      <Card title="Who carried the load"
            hint="Share of load by load size. This is the number to judge a P12 change on.">
        <div className="space-y-1">
          {data.share.filter((s) => s.samples > 0).map((s) => (
            <div key={s.from_w} className="py-1">
              <div className="flex items-baseline justify-between gap-2 mb-0.5">
                <span className="text-xs font-medium">
                  {s.from_w}–{s.to_w ?? '∞'} W
                </span>
                <span className="text-xs tnum" style={{ color: 'var(--text-tertiary)' }}>
                  {s.samples} samples · mean {Math.round(s.mean_load_w ?? 0)} W
                </span>
              </div>
              <BarRow label="Battery" pct={s.battery_pct} color={SERIES.battery} />
              <BarRow label="Solar" pct={s.pv_pct} color={SERIES.pv} />
              <BarRow label="Grid" pct={s.grid_pct} color={SERIES.grid} />
            </div>
          ))}
        </div>
        <Note>
          Conditioning on load size is what makes this comparable across days.
          A weekly energy total cannot separate a setting change from the
          weather — in winter the day-to-day swing in solar yield is several
          times larger than any setpoint effect.
        </Note>
      </Card>

      {dawn.length > 1 && (
        <Card title="Resting voltage before sunrise"
              hint="Measured 04:00–06:00, with no charge or load. A steady decline means capacity is going.">
          <TimeSeries data={dawn} unit="V" digits={2} height={200}
                      series={[{ key: 'bat_v_dawn', name: 'Dawn resting voltage',
                                 color: SERIES.battery }]}
                      refLines={[{ y: 50.92, label: 'full · 50.9 V' },
                                 { y: 48.59, label: '50% · 48.6 V' }]} />
          <Note>{data.note}</Note>
        </Card>
      )}
    </div>
  );
}
