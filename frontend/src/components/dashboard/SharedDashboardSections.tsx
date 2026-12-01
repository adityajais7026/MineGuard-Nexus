import { Link } from 'react-router-dom';
import { CheckCircle2 } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { SimulatedBadge, StatusBadge } from '@/components/ui/StatusBadge';
import type { ComplianceCounts, DashboardOverviewResponse } from './types';

export function IncidentTrendChart({
  data,
  title = '7-Day Incident & Resolution Trend',
  subtitle = 'Daily reported vs verified-resolved incidents',
}: {
  data: DashboardOverviewResponse['safety_trends'];
  title?: string;
  subtitle?: string;
}) {
  return (
    <section className="gov-card p-4">
      <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
        <div>
          <h2 className="text-sm font-bold text-navy-950">{title}</h2>
          <p className="text-xs text-slate-600">{subtitle}</p>
        </div>
        <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
          Open Incidents
        </Link>
      </div>
      <div className="h-60 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#475569' }} />
            <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#475569' }} />
            <Tooltip />
            <Legend wrapperStyle={{ fontSize: '12px' }} />
            <Bar dataKey="reported" name="Reported" fill="#C25E00" radius={[2, 2, 0, 0]} />
            <Bar dataKey="resolved" name="Resolved" fill="#0F223D" radius={[2, 2, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

export function ComplianceBreakdownCard({
  counts,
  title = 'Statutory Compliance Status Breakdown',
}: {
  counts: ComplianceCounts;
  title?: string;
}) {
  const total =
    counts.compliant +
    counts.under_review +
    counts.pending_evidence +
    counts.non_compliant +
    counts.expired;
  const rows: Array<{ label: string; count: number; color: string }> = [
    { label: 'Compliant', count: counts.compliant, color: 'bg-emerald-600' },
    { label: 'Under Review', count: counts.under_review, color: 'bg-blue-600' },
    { label: 'Pending Evidence', count: counts.pending_evidence, color: 'bg-amber-500' },
    { label: 'Non-Compliant', count: counts.non_compliant, color: 'bg-red-600' },
    { label: 'Expired', count: counts.expired, color: 'bg-rose-800' },
  ];

  return (
    <section className="gov-card p-4">
      <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
        <h2 className="text-sm font-bold text-navy-950">{title}</h2>
        <Link to="/compliance" className="text-xs font-semibold text-navy-800 hover:underline">
          Compliance Register
        </Link>
      </div>
      {total === 0 ? (
        <p className="py-4 text-center text-xs text-slate-500">No compliance records in scope.</p>
      ) : (
        <div className="space-y-2.5">
          {rows.map((r) => {
            const pct = Math.round((r.count / total) * 100);
            return (
              <div key={r.label} className="text-xs">
                <div className="mb-1 flex items-center justify-between">
                  <span className="font-medium text-slate-800">{r.label}</span>
                  <span className="font-semibold tabular-nums text-slate-700">
                    {r.count} ({pct}%)
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded bg-slate-100">
                  <div className={`h-full ${r.color}`} style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

export function DepartmentPerformanceTable({
  rows,
}: {
  rows: DashboardOverviewResponse['department_performance'];
}) {
  return (
    <section className="gov-card p-4 overflow-x-auto">
      <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
        <h2 className="text-sm font-bold text-navy-950">Department-Wise Governance Summary</h2>
        <span className="text-xs text-slate-500">Live database aggregation</span>
      </div>
      {rows.length === 0 ? (
        <p className="py-6 text-center text-xs text-slate-500">No departments in authorized scope.</p>
      ) : (
        <table className="w-full text-left text-xs">
          <thead className="bg-navy-50 text-slate-700 uppercase">
            <tr>
              <th className="px-3 py-2 font-semibold">Department</th>
              <th className="px-3 py-2 font-semibold text-right">Open Incidents</th>
              <th className="px-3 py-2 font-semibold text-right">Resolved</th>
              <th className="px-3 py-2 font-semibold text-right">Pending Actions</th>
              <th className="px-3 py-2 font-semibold text-right">Compliance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {rows.map((d) => (
              <tr key={d.code + d.department} className="hover:bg-slate-50">
                <td className="px-3 py-2.5 font-medium text-slate-900">
                  {d.department} <span className="text-slate-500">({d.code})</span>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">{d.open_incidents}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{d.resolved_incidents}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{d.pending_actions}</td>
                <td className="px-3 py-2.5 text-right font-semibold tabular-nums">{d.compliance_pct}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function EnvironmentalSnapshotCard({
  snapshot,
  isSimulated,
  canOpenConsole,
}: {
  snapshot: DashboardOverviewResponse['environmental_snapshot'];
  isSimulated: boolean;
  canOpenConsole: boolean;
}) {
  return (
    <section className="gov-card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2.5">
        <div>
          <h2 className="text-sm font-bold text-navy-950">Environmental Telemetry Snapshot</h2>
          <p className="text-xs text-slate-600">Latest gas, thermal &amp; dust readings</p>
        </div>
        {isSimulated && <SimulatedBadge />}
      </div>
      <div className="divide-y divide-surface-border">
        {snapshot.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-500">No sensor telemetry recorded.</p>
        ) : (
          snapshot.slice(0, 7).map((sensor) => (
            <div key={sensor.sensor_code} className="flex items-center justify-between py-2 text-xs">
              <div className="min-w-0 pr-2">
                <div className="font-semibold text-slate-900 uppercase truncate">
                  {sensor.parameter_type.replace(/_/g, ' ')}
                </div>
                <div className="text-[11px] text-slate-500 truncate">
                  {sensor.sensor_code}
                  {sensor.location_name ? ` • ${sensor.location_name}` : ''}
                </div>
              </div>
              <div className="flex items-center gap-2.5 shrink-0">
                <span className="font-bold text-slate-900 tabular-nums">
                  {sensor.value} {sensor.unit}
                </span>
                <StatusBadge value={sensor.alert_level} />
              </div>
            </div>
          ))
        )}
      </div>
      {canOpenConsole && (
        <div className="mt-3 border-t border-surface-border pt-2.5 text-right">
          <Link to="/environmental" className="text-xs font-semibold text-navy-800 hover:underline">
            Open Environmental Console
          </Link>
        </div>
      )}
    </section>
  );
}

export function PriorityAlertsPanel({
  alerts,
  activities,
  showAuditLink,
  title = 'Priority Alerts & Recent Activity',
}: {
  alerts: DashboardOverviewResponse['priority_alerts'];
  activities: DashboardOverviewResponse['recent_activities'];
  showAuditLink: boolean;
  title?: string;
}) {
  return (
    <section className="gov-card p-4">
      <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
        <h2 className="text-sm font-bold text-navy-950">{title}</h2>
        <CheckCircle2 className="h-4 w-4 text-navy-800" aria-hidden="true" />
      </div>
      <div className="space-y-2.5">
        {alerts.length === 0 ? (
          <p className="rounded border border-surface-border bg-surface-muted p-3 text-xs text-slate-500">
            No pending alerts for your account.
          </p>
        ) : (
          alerts.slice(0, 4).map((alert) => (
            <div key={alert.id} className="rounded border border-surface-border bg-surface-muted p-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-900">{alert.title}</span>
                <StatusBadge value={alert.priority} />
              </div>
              <p className="mt-1 text-slate-600">{alert.message}</p>
            </div>
          ))
        )}
        {activities.length > 0 && (
          <div className="border-t border-surface-border pt-2.5">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Recent Audit &amp; Workflow Events
              </h3>
              {showAuditLink && (
                <Link to="/audit" className="text-[11px] font-semibold text-navy-800 hover:underline">
                  Full Audit Trail
                </Link>
              )}
            </div>
            <ul className="space-y-1.5 text-xs text-slate-700">
              {activities.slice(0, 6).map((act) => (
                <li key={act.id} className="flex items-center justify-between gap-2">
                  <span className="truncate">
                    <span className="font-medium text-navy-900">{act.action.replace(/_/g, ' ')}</span>{' '}
                    <span className="text-slate-500">({act.entity_type})</span>
                  </span>
                  <span className="shrink-0 text-[11px] text-slate-500">
                    {new Date(act.created_at).toLocaleDateString()}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
