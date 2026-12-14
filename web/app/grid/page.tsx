'use client';

import { HourHeat } from '@/components/charts';
import { Card, DataTable, Empty, ErrorBox, Loading, Note, Pill, Stat } from '@/components/ui';
import { N, useApi } from '@/lib/api';

type Outage = {
  id: number; started: string; ended: string | null; duration_s: number | null;
  bat_wh_out: number | null; pv_wh: number | null; bat_v_min: number | null;
  soc_start: number | null; soc_end: number | null; load_w_max: number | null;
};

type Resp = {
  outages: Outage[];
  by_hour: { hour: number; grid_w: number }[];
  outage_detection: boolean;
  note: string | null;
};

const mins = (s: number | null) => s === null ? '—' : `${Math.round(s / 60)} min`;

export default function GridPage() {
  const { data, error, loading } = useApi<Resp>('/api/grid?days=30', 120000);

  if (error) return <ErrorBox message={error} />;
  if (loading || !data) return <Loading what="grid history" />;

  const total = data.outages.reduce((a, o) => a + (o.duration_s ?? 0), 0);
  const peakHour = data.by_hour.reduce(
    (a, b) => (b.grid_w > (a?.grid_w ?? -1) ? b : a), data.by_hour[0]);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Grid and outages</h1>
        <p className="text-sm mt-1 max-w-prose leading-relaxed"
           style={{ color: 'var(--text-secondary)' }}>
          When the grid is gone there is nothing for the transfer threshold to
          hand over to, so the only protection left is the low-voltage cutoff.
          That makes outage behaviour worth watching separately from everything
          else.
        </p>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Outages (30 d)" value={String(data.outages.length)} emphasis />
        <Stat label="Total time off grid" value={mins(total)} emphasis />
        <Stat label="Heaviest grid hour"
              value={peakHour ? `${String(peakHour.hour).padStart(2, '0')}:00` : '—'}
              sub={peakHour ? `${Math.round(peakHour.grid_w)} W average` : undefined} />
        <Stat label="Detection"
              value={data.outage_detection ? 'Active' : 'Unavailable'}
              sub={data.outage_detection ? 'grid voltage present' : 'needs Modbus'} />
      </div>

      {!data.outage_detection && data.note && (
        <Card>
          <div className="flex items-start gap-3">
            <Pill tone="warn">Not detecting</Pill>
            <p className="text-sm leading-relaxed flex-1 min-w-0"
               style={{ color: 'var(--text-secondary)' }}>
              {data.note}
            </p>
          </div>
        </Card>
      )}

      <Card title="Grid draw by hour of day"
            hint="Averaged over the last 30 days. Shows when you lean on the grid hardest.">
        <HourHeat data={data.by_hour} />
      </Card>

      <Card title="Outage log">
        {data.outages.length === 0 ? (
          <Empty title="No outages recorded">
            {data.outage_detection
              ? 'Nothing detected in the last 30 days.'
              : 'Detection needs grid voltage, which only the Modbus source reports.'}
          </Empty>
        ) : (
          <>
            <DataTable
              columns={['Started', 'Duration', 'Battery supplied', 'Solar supplied',
                        'Lowest bank V', 'SOC start → end', 'Peak load']}
              rows={data.outages.map((o) => [
                new Date(o.started).toLocaleString(),
                mins(o.duration_s),
                o.bat_wh_out === null ? null : `${Math.round(o.bat_wh_out)} Wh`,
                o.pv_wh === null ? null : `${Math.round(o.pv_wh)} Wh`,
                N(o.bat_v_min, 2, 'V'),
                o.soc_start === null ? null
                  : `${Math.round(o.soc_start)}% → ${o.soc_end === null ? '?' : Math.round(o.soc_end) + '%'}`,
                o.load_w_max === null ? null : `${Math.round(o.load_w_max)} W`,
              ])} />
            <Note>
              The number that matters here is the lowest bank voltage. On a
              mismatched pack the weakest batteries sag far below the string
              average, so a total that still looks acceptable can hide
              individual batteries near cell reversal.
            </Note>
          </>
        )}
      </Card>
    </div>
  );
}
