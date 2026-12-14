'use client';

import { useMemo, useState } from 'react';
import { TimeSeries } from '@/components/charts';
import { Card, DataTable, Empty, ErrorBox, Loading, Note, SERIES, Stat, Toggle } from '@/components/ui';
import { day, N, useApi } from '@/lib/api';

type Daily = {
  day: string; pv_kwh: number | null; load_kwh: number | null;
  grid_kwh: number | null; curtailed_kwh: number | null;
  recoverable_kwh: number | null; pv_peak_w: number | null;
  clear_sky_ratio: number | null; bat_share_1000: number | null;
  mode_transitions: number | null; bat_v_dawn: number | null;
};

type Monthly = {
  month: string; pv_kwh: number | null; ratio: number | null;
  peak_w: number | null; days: number;
};

type Resp = { daily: Daily[]; monthly: Monthly[]; note: string };

export default function TrendsPage() {
  const [days, setDays] = useState('180');
  const [view, setView] = useState('chart');
  const { data, error, loading } = useApi<Resp>(`/api/trends?days=${days}`, 600000);

  const series = useMemo(() => (data?.daily ?? []).map((d) => ({
    label: day(d.day), pv_kwh: d.pv_kwh, load_kwh: d.load_kwh, grid_kwh: d.grid_kwh,
  })), [data]);

  const ratio = useMemo(() => (data?.monthly ?? []).map((m) => ({
    label: new Date(m.month).toLocaleDateString([], { month: 'short' }),
    ratio: m.ratio, peak_kw: m.peak_w === null ? null : m.peak_w / 1000,
  })), [data]);

  if (error) return <ErrorBox message={error} />;
  if (loading || !data) return <Loading what="trends" />;
  if (!data.daily.length) {
    return <Empty title="No daily history yet">
      Load it with <code>python3 tools/backfill.py --from-cloud --days 180</code>
    </Empty>;
  }

  const withPv = data.daily.filter((d) => (d.pv_kwh ?? 0) > 0);
  const mean = withPv.reduce((a, d) => a + (d.pv_kwh ?? 0), 0) / Math.max(1, withPv.length);
  const sd = Math.sqrt(withPv.reduce(
    (a, d) => a + ((d.pv_kwh ?? 0) - mean) ** 2, 0) / Math.max(1, withPv.length - 1));
  const bestPeak = Math.max(...data.daily.map((d) => d.pv_peak_w ?? 0));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Trends</h1>
          <p className="text-sm mt-1 max-w-prose leading-relaxed"
             style={{ color: 'var(--text-secondary)' }}>
            Seasonal change swamps everything else in this data. These views try
            to separate what the sun did from what the system did.
          </p>
        </div>
        <div className="flex gap-2">
          <Toggle label="Window" value={days} onChange={setDays}
                  options={[{ value: '30', label: '30d' }, { value: '90', label: '90d' },
                            { value: '180', label: '180d' }, { value: '365', label: '1y' }]} />
          <Toggle label="View" value={view} onChange={setView}
                  options={[{ value: 'chart', label: 'Chart' },
                            { value: 'table', label: 'Table' }]} />
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Mean daily solar" value={N(mean, 2, 'kWh')} emphasis
              accent={SERIES.pv} />
        <Stat label="Day-to-day spread" value={`± ${N(sd, 2, 'kWh')}`}
              sub={`${Math.round(100 * sd / Math.max(mean, 0.01))}% of the mean`} emphasis />
        <Stat label="Best peak seen" value={N(bestPeak / 1000, 2, 'kW')}
              sub="array health check" />
        <Stat label="Days with data" value={String(data.daily.length)} />
      </div>

      <Card>
        <p className="text-sm leading-relaxed max-w-prose"
           style={{ color: 'var(--text-secondary)' }}>
          <strong style={{ color: 'var(--text-primary)' }}>
            That spread figure is the one to remember.
          </strong>{' '}
          With a day-to-day standard deviation this large, comparing one week
          against the next cannot resolve a change worth a few tenths of a
          kilowatt-hour a day — you would need months in each arm. Use the
          setpoint replay on the Peaks page instead, or compare like load
          against like load.
        </p>
      </Card>

      <Card title="Daily energy">
        {view === 'chart'
          ? <TimeSeries data={series} height={280} unit="kWh" digits={2} series={[
              { key: 'pv_kwh', name: 'Solar', color: SERIES.pv },
              { key: 'load_kwh', name: 'Load', color: SERIES.load },
              { key: 'grid_kwh', name: 'Grid', color: SERIES.grid },
            ]} />
          : <DataTable columns={['Day', 'Solar kWh', 'Load kWh', 'Grid kWh',
                                 'Curtailed kWh', 'Peak W', 'Clear-sky ratio']}
                       rows={data.daily.slice().reverse().slice(0, 60).map((d) => [
                         day(d.day), d.pv_kwh, d.load_kwh, d.grid_kwh,
                         d.curtailed_kwh, d.pv_peak_w, d.clear_sky_ratio])} />}
      </Card>

      {ratio.length > 1 && (
        <Card title="Array health by month"
              hint="Clear-sky ratio and best peak. A falling ratio with a steady peak points at soiling.">
          <TimeSeries data={ratio} height={220} unit="" digits={2} series={[
            { key: 'ratio', name: 'Clear-sky ratio', color: SERIES.pv },
            { key: 'peak_kw', name: 'Best peak (kW)', color: SERIES.grid, dashed: true },
          ]} />
          <Note>{data.note}</Note>
        </Card>
      )}
    </div>
  );
}
