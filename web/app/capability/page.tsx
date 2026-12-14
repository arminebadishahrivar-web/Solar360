'use client';

import { useMemo, useState } from 'react';
import { CapabilityChart } from '@/components/charts';
import { Card, DataTable, Empty, ErrorBox, Loading, Note, Stat, Toggle } from '@/components/ui';
import { clock, N, useApi } from '@/lib/api';

type Resp = {
  points: { ts: string; pv_w: number | null; load_w: number | null;
            capability_w: number | null }[];
  summary: { curtailed_kwh: number; recoverable_kwh: number;
             throttle_h: number; hours: number; note: string };
  envelope_days: number;
};

export default function CapabilityPage() {
  const [days, setDays] = useState('1');
  const [view, setView] = useState('chart');
  const { data, error, loading } = useApi<Resp>(
    `/api/capability?days=${days}&envelope_days=90`, 300000);

  const chart = useMemo(() => (data?.points ?? []).map((p) => ({
    ...p, label: clock(p.ts),
  })), [data]);

  if (error) return <ErrorBox message={error} />;
  if (loading) return <Loading what="capability analysis" />;
  if (!data || chart.length === 0) {
    return <Empty title="Not enough data yet">
      Run the backfill to load history: <code>python3 tools/backfill.py --from-cloud --days 180</code>
    </Empty>;
  }

  const s = data.summary;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Capability and curtailment</h1>
        <p className="text-sm mt-1 max-w-prose leading-relaxed"
           style={{ color: 'var(--text-secondary)' }}>
          An SPF inverter cannot export. Its solar output is capped by whatever
          the house happens to be drawing at that moment, so output is not a
          measure of what the array could make. Every winter this makes a
          perfectly healthy array look like a failing one.
        </p>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Curtailed" value={N(s.curtailed_kwh, 2, 'kWh')}
              sub="capability nothing wanted" emphasis />
        <Stat label="Recoverable" value={N(s.recoverable_kwh, 2, 'kWh')}
              sub="solar the load missed" emphasis />
        <Stat label="Throttled" value={N(s.throttle_h, 2, 'h')}
              sub="array held back" />
        <Stat label="Envelope window" value={`${data.envelope_days} d`}
              sub="history behind the estimate" />
      </div>

      <Card title="Actual output against array capability"
            right={
              <div className="flex gap-2">
                <Toggle label="Days" value={days} onChange={setDays}
                        options={[{ value: '1', label: '1d' },
                                  { value: '3', label: '3d' },
                                  { value: '7', label: '7d' }]} />
                <Toggle label="View" value={view} onChange={setView}
                        options={[{ value: 'chart', label: 'Chart' },
                                  { value: 'table', label: 'Table' }]} />
              </div>
            }>
        {view === 'chart'
          ? <CapabilityChart data={chart} height={320} />
          : <DataTable columns={['Time', 'Actual PV W', 'Capability W', 'Load W', 'Spare W']}
                       rows={chart.slice(-80).reverse().map((p) => [
                         String(p.label), p.pv_w, p.capability_w, p.load_w,
                         p.capability_w !== null && p.pv_w !== null
                           ? Math.max(0, Math.round(p.capability_w - p.pv_w)) : null])} />}
        <Note>{s.note}</Note>
      </Card>

      <Card title="Reading the two numbers">
        <div className="grid sm:grid-cols-2 gap-4 text-sm leading-relaxed"
             style={{ color: 'var(--text-secondary)' }}>
          <div>
            <p className="font-medium mb-1" style={{ color: 'var(--text-primary)' }}>
              Curtailed
            </p>
            <p>
              What the array could have produced but nothing asked for. It is
              an estimate, not a measurement: household load capped every
              observation behind it, and the clearest day in the window sets
              the bar for the cloudy ones. Read the trend, not the absolute.
            </p>
          </div>
          <div>
            <p className="font-medium mb-1" style={{ color: 'var(--text-primary)' }}>
              Recoverable
            </p>
            <p>
              Load that was served from elsewhere while the array had spare
              capability at that same moment. This is the part a mode change
              can actually win back, and it is usually far smaller than the
              curtailment headline. Judge a change against this number, not
              against curtailment.
            </p>
          </div>
        </div>
      </Card>
    </div>
  );
}
