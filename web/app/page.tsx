'use client';

import { useMemo, useState } from 'react';
import Flow from '@/components/flow';
import { TimeSeries } from '@/components/charts';
import { Card, DataTable, Empty, ErrorBox, Loading, Note, SERIES, Stat, Toggle } from '@/components/ui';
import { clock, N, useApi, useLive, W } from '@/lib/api';

type Live = {
  empty?: boolean; ts: string; source: string;
  pv_w: number | null; load_w: number | null; grid_w: number | null;
  bat_w: number | null; bat_v: number | null; soc: number | null;
  bus_v: number | null; inv_temp: number | null;
  pv_to_load_w: number; pv_to_batt_w: number;
  batt_to_load_w: number; grid_to_load_w: number;
  per_battery_v: number | null;
  soc_reading_valid: boolean; rested_soc_estimate: number | null;
  soc_note: string | null;
};

type Point = Record<string, number | string | null>;

export default function LivePage() {
  const { data: live, error } = useLive<Live>(5000);
  const [range, setRange] = useState('12');
  const { data: series } = useApi<{ points: Point[]; resolution: string }>(
    `/api/series?hours=${range}`, 60000);
  const [view, setView] = useState('chart');

  const chart: Point[] = useMemo(() => (series?.points ?? []).map((p) => ({
    ...p, label: clock(String(p.ts)),
  })), [series]);

  if (error) return <ErrorBox message={error} />;
  if (!live) return <Loading what="live values" />;
  if (live.empty) {
    return (
      <Empty title="No samples yet">
        The collector has not written anything. Check its logs with
        {' '}<code>docker compose logs -f collector</code>, and confirm the
        Growatt credentials in your <code>.env</code>.
      </Empty>
    );
  }

  const mode = live.bus_v === null ? null : live.bus_v > 445 ? 'Line (grid)' : 'Battery';

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold">Right now</h1>
        <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
          {clock(live.ts)} · source {live.source}
        </p>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Solar" value={W(live.pv_w)} accent={SERIES.pv} emphasis />
        <Stat label="House load" value={W(live.load_w)} accent={SERIES.load} emphasis />
        <Stat label="Grid" value={W(live.grid_w)} accent={SERIES.grid} emphasis
              sub={(live.grid_w ?? 0) > 5 ? 'importing' : 'not drawing'} />
        <Stat label="Battery" value={W(live.bat_w)} accent={SERIES.battery} emphasis
              sub={(live.bat_w ?? 0) > 5 ? 'discharging'
                   : (live.bat_w ?? 0) < -5 ? 'charging' : 'idle'} />
      </div>

      <div className="grid lg:grid-cols-5 gap-4">
        <Card title="Power flow" className="lg:col-span-2">
          <Flow pv={live.pv_w ?? 0} load={live.load_w ?? 0}
                grid={live.grid_w ?? 0} batt={live.bat_w ?? 0}
                pvToLoad={live.pv_to_load_w} pvToBatt={live.pv_to_batt_w}
                battToLoad={live.batt_to_load_w} gridToLoad={live.grid_to_load_w} />
        </Card>

        <Card title="Battery" className="lg:col-span-3">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Stat label="Bank voltage" value={N(live.bat_v, 2, 'V')} />
            <Stat label="Per battery" value={N(live.per_battery_v, 2, 'V')}
                  sub="string average" />
            <Stat label="State of charge"
                  value={live.soc_reading_valid
                    ? N(live.rested_soc_estimate, 0, '%') : '—'}
                  sub={live.soc_reading_valid ? 'from resting voltage' : 'not readable now'} />
            <Stat label="Mode" value={mode ?? '—'}
                  sub={live.inv_temp !== null ? `inverter ${N(live.inv_temp, 0, '°C')}` : undefined} />
          </div>
          {live.soc_note && <Note>{live.soc_note}</Note>}
          {!live.soc_note && (
            <Note>
              Per-battery voltage here is the string average. With a mismatched
              pack the real spread between batteries can be several volts, and
              the inverter cannot see it — only a multimeter at the terminals can.
            </Note>
          )}
        </Card>
      </div>

      <Card title="Today" hint={series ? `${series.resolution} resolution` : undefined}
            right={
              <div className="flex gap-2">
                <Toggle label="Time range" value={range} onChange={setRange}
                        options={[{ value: '6', label: '6h' },
                                  { value: '12', label: '12h' },
                                  { value: '24', label: '24h' },
                                  { value: '72', label: '3d' }]} />
                <Toggle label="View" value={view} onChange={setView}
                        options={[{ value: 'chart', label: 'Chart' },
                                  { value: 'table', label: 'Table' }]} />
              </div>
            }>
        {chart.length === 0 ? (
          <p className="text-sm py-8 text-center" style={{ color: 'var(--text-secondary)' }}>
            No samples in this window.
          </p>
        ) : view === 'chart' ? (
          <TimeSeries data={chart} height={300} series={[
            { key: 'pv_w', name: 'Solar', color: SERIES.pv },
            { key: 'load_w', name: 'Load', color: SERIES.load },
            { key: 'grid_w', name: 'Grid', color: SERIES.grid },
            { key: 'bat_w', name: 'Battery', color: SERIES.battery },
          ]} />
        ) : (
          <DataTable columns={['Time', 'Solar W', 'Load W', 'Grid W', 'Battery W', 'Bank V']}
                     rows={chart.slice(-60).reverse().map((p) => [
                       String(p.label), p.pv_w as number, p.load_w as number,
                       p.grid_w as number, p.bat_w as number, p.bat_v as number])} />
        )}
      </Card>
    </div>
  );
}
