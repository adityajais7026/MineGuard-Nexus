import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  Info,
  ListChecks,
  ShieldAlert,
  Users,
} from 'lucide-react';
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
import { api } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { KpiCard } from '@/components/ui/KpiCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { SimulatedBadge, StatusBadge } from '@/components/ui/StatusBadge';
import { ROLE_LABELS, type Mine } from '@/types';

type DataScope = 'all' | 'operational' | 'demo';

interface OverviewResponse {
  kpis: {
    total_workers: number;
    active_incidents: number;
    critical_alerts: number;
    pending_corrective_actions: number;
    overdue_corrective_actions: number;
    resolved_incidents: number;
    compliance_percentage: number;
    upcoming_inspections: number;
    environmental_status: string;
    environmental_alerts: number;
    environmental_is_simulated: boolean;
    ai_pending_reviews: number;
  };
  data_breakdown?: {
    operational_incidents: number;
    demo_incidents: number;
    operational_actions: number;
    demo_actions: number;
    operational_compliance: number;
    demo_compliance: number;
    operational_inspections: number;
    demo_inspections: number;
    has_demo_data: boolean;
  };
  safety_trends: Array<{ date: string; reported: number; resolved: number }>;
  department_performance: Array<{
    department: string;
    code: string;
    open_incidents: number;
    resolved_incidents: number;
    pending_actions: number;
    compliance_pct: number;
  }>;
  recent_incidents: Array<{
    id: string;
    incident_number: string;
    title: string;
    category: string;
    severity: string;
    status: string;
    is_demo?: boolean;
    reported_at: string;
  }>;
  environmental_snapshot: Array<{
    sensor_code: string;
    parameter_type: string;
    value: number;
    unit: string;
    alert_level: string;
    is_simulated: boolean;
    recorded_at: string;
  }>;
  priority_alerts: Array<{
    id: string;
    title: string;
    message: string;
    priority: string;
    is_read: boolean;
    created_at: string;
  }>;
  recent_activities: Array<{
    id: string;
    action: string;
    entity_type: string;
    entity_id: string | null;
    created_at: string;
  }>;
}

export function DashboardPage() {
  const { user, hasPermission } = useAuth();
  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;

  const [mineFilter, setMineFilter] = useState('');
  const [dataScope, setDataScope] = useState<DataScope>('all');

  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
    enabled: isSuperAdmin,
  });

  const { data, isLoading, isError } = useQuery({
    queryKey: ['dashboard-overview', mineFilter, dataScope],
    queryFn: async () => {
      const params = new URLSearchParams({ data_scope: dataScope });
      if (isSuperAdmin && mineFilter) params.set('mine_id', mineFilter);
      return (await api.get<OverviewResponse>(`/dashboard/overview?${params}`)).data;
    },
  });

  const primaryRole = user?.roles[0] ? ROLE_LABELS[user.roles[0]] || user.roles[0] : 'User';

  if (isLoading) {
    return <div className="gov-card p-6 text-sm text-slate-600">Loading operational governance data...</div>;
  }

  if (isError || !data) {
    return (
      <div className="gov-card p-6 border-red-300 bg-status-critical-bg text-sm text-status-critical">
        Failed to retrieve dashboard telemetry from backend API.
      </div>
    );
  }

  const { kpis, data_breakdown } = data;
  const selectedMineObj = mines.find((m) => m.id === mineFilter);
  const scopeLabel = isSuperAdmin
    ? selectedMineObj
      ? `${selectedMineObj.name} (${selectedMineObj.code})`
      : 'All Configured Mines'
    : user?.mine_name || 'Assigned Mine';

  return (
    <div className="space-y-6">
      <PageHeader
        title="Governance & Compliance Overview"
        description={`Role View: ${primaryRole} | Scope: ${scopeLabel}`}
        actions={
          <div className="flex flex-wrap gap-2">
            {hasPermission('incidents:create') && (
              <Link to="/incidents" className="gov-btn-accent text-xs">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                Report Incident / Hazard
              </Link>
            )}
            {hasPermission('ai_monitoring:upload') && (
              <Link to="/ai-monitoring" className="gov-btn-primary text-xs">
                <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                AI Safety Inspection
              </Link>
            )}
            {hasPermission('reports:view') && (
              <Link to="/reports" className="gov-btn-secondary text-xs">
                Export Reports
              </Link>
            )}
          </div>
        }
      />

      {/* Scope Controls Bar (Super Admin Mine Drill-down & Data Scope Selector) */}
      {(isSuperAdmin || data_breakdown?.has_demo_data) && (
        <section
          aria-label="Dashboard Scope Filters"
          className="gov-card px-4 py-3 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex flex-wrap items-center gap-3 text-xs">
            {isSuperAdmin && mines.length > 0 && (
              <div className="flex items-center gap-2">
                <label htmlFor="dash-mine-filter" className="font-semibold text-slate-700">
                  Mine:
                </label>
                <select
                  id="dash-mine-filter"
                  value={mineFilter}
                  onChange={(e) => setMineFilter(e.target.value)}
                  className="gov-input py-1 text-xs w-56"
                >
                  <option value="">All Configured Mines</option>
                  {mines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} ({m.code})
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="flex items-center gap-2">
              <label htmlFor="dash-data-scope" className="font-semibold text-slate-700">
                Dataset:
              </label>
              <select
                id="dash-data-scope"
                value={dataScope}
                onChange={(e) => setDataScope(e.target.value as DataScope)}
                className="gov-input py-1 text-xs w-48"
              >
                <option value="all">All (Operational + Demo)</option>
                <option value="operational">Operational Only</option>
                <option value="demo">Demo Records Only</option>
              </select>
            </div>
          </div>

          {data_breakdown?.has_demo_data && dataScope !== 'operational' && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-amber-900">
              <span className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-50 px-2 py-0.5 font-medium">
                <Info className="h-3.5 w-3.5 text-industrial-orange" aria-hidden="true" />
                Includes demo data ({data_breakdown.demo_incidents} demo vs {data_breakdown.operational_incidents}{' '}
                operational incidents)
              </span>
              <button
                type="button"
                onClick={() => setDataScope('operational')}
                className="font-semibold text-navy-800 hover:underline"
              >
                Switch to Operational Only
              </button>
            </div>
          )}
        </section>
      )}

      {/* Primary Operational KPI Grid */}
      <section aria-label="Operational Key Performance Indicators" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Active Incidents"
          value={kpis.active_incidents}
          subtext={`${kpis.resolved_incidents} resolved / closed`}
          icon={AlertTriangle}
          tone={kpis.active_incidents > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="Critical Safety Alerts"
          value={kpis.critical_alerts}
          subtext={`${kpis.ai_pending_reviews} AI events pending review`}
          icon={ShieldAlert}
          tone={kpis.critical_alerts > 0 ? 'critical' : 'default'}
        />
        <KpiCard
          label="Pending Corrective Actions"
          value={kpis.pending_corrective_actions}
          subtext={`${kpis.overdue_corrective_actions} overdue requiring escalation`}
          icon={ListChecks}
          tone={kpis.overdue_corrective_actions > 0 ? 'critical' : 'warning'}
        />
        <KpiCard
          label="Compliance Rate"
          value={`${kpis.compliance_percentage}%`}
          subtext={`${kpis.upcoming_inspections} inspections scheduled`}
          icon={FileCheck2}
          tone={kpis.compliance_percentage >= 80 ? 'compliant' : 'warning'}
        />
      </section>

      {/* Secondary Operational Strip */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiCard
          label="Registered Workforce"
          value={kpis.total_workers}
          subtext="Active personnel in authorized scope"
          icon={Users}
        />
        <KpiCard
          label="Upcoming Inspections"
          value={kpis.upcoming_inspections}
          subtext="Scheduled & in-progress audits"
          icon={ClipboardCheck}
        />
        <KpiCard
          label="Environmental Status"
          value={kpis.environmental_status.toUpperCase()}
          subtext={`${kpis.environmental_alerts} active threshold alert(s)`}
          icon={Activity}
          tone={
            kpis.environmental_status === 'critical'
              ? 'critical'
              : kpis.environmental_status === 'warning'
                ? 'warning'
                : 'compliant'
          }
        />
      </section>

      {/* Charts + Environmental Snapshot */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Safety Trends Chart */}
        <section className="gov-card p-4 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">7-Day Incident & Resolution Trend</h2>
              <p className="text-xs text-slate-600">Daily reported vs verified-resolved incidents</p>
            </div>
            <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
              View All Incidents
            </Link>
          </div>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.safety_trends} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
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

        {/* Environmental Sensor Snapshot */}
        <section className="gov-card p-4 lg:col-span-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">Environmental Telemetry Snapshot</h2>
              <p className="text-xs text-slate-600">Latest gas, thermal & dust readings</p>
            </div>
            {kpis.environmental_is_simulated && <SimulatedBadge />}
          </div>

          <div className="divide-y divide-surface-border">
            {data.environmental_snapshot.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-500">No sensor telemetry recorded.</p>
            ) : (
              data.environmental_snapshot.map((sensor) => (
                <div key={sensor.sensor_code} className="flex items-center justify-between py-2.5 text-xs">
                  <div>
                    <div className="font-semibold text-slate-900 uppercase">
                      {sensor.parameter_type.replace(/_/g, ' ')}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {sensor.sensor_code} {sensor.is_simulated ? '• Simulated' : '• Live IoT'}
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="font-bold text-slate-900 tabular-nums">
                      {sensor.value} {sensor.unit}
                    </span>
                    <StatusBadge value={sensor.alert_level} />
                  </div>
                </div>
              ))
            )}
          </div>
          {hasPermission('environmental:view') && (
            <div className="mt-3 border-t border-surface-border pt-2.5 text-right">
              <Link to="/environmental" className="text-xs font-semibold text-navy-800 hover:underline">
                Open Environmental Console
              </Link>
            </div>
          )}
        </section>
      </div>

      {/* Department Performance Table + Priority Alerts & Recent Incidents */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {data.department_performance.length > 0 && (
          <section className="gov-card p-4 lg:col-span-7 overflow-x-auto">
            <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
              <h2 className="text-sm font-bold text-navy-950">Department-Wise Governance Summary</h2>
              <span className="text-xs text-slate-500">Live backend aggregation</span>
            </div>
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
                {data.department_performance.map((d) => (
                  <tr key={d.code} className="hover:bg-slate-50">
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
          </section>
        )}

        {/* Priority Alerts & Activity Feed */}
        <section className={`gov-card p-4 ${data.department_performance.length > 0 ? 'lg:col-span-5' : 'lg:col-span-12'}`}>
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <h2 className="text-sm font-bold text-navy-950">Priority Alerts & Recent Activity</h2>
            <CheckCircle2 className="h-4 w-4 text-navy-800" aria-hidden="true" />
          </div>
          <div className="space-y-3">
            {data.priority_alerts.slice(0, 3).map((alert) => (
              <div key={alert.id} className="rounded border border-surface-border bg-surface-muted p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-slate-900">{alert.title}</span>
                  <StatusBadge value={alert.priority} />
                </div>
                <p className="mt-1 text-slate-600">{alert.message}</p>
              </div>
            ))}
            <div className="border-t border-surface-border pt-2.5">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Recent Audit / Operational Events
                </h3>
                {hasPermission('audit:view') && (
                  <Link to="/audit" className="text-[11px] font-semibold text-navy-800 hover:underline">
                    Full Audit Trail
                  </Link>
                )}
              </div>
              <ul className="space-y-1.5 text-xs text-slate-700">
                {data.recent_activities.slice(0, 5).map((act) => (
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
          </div>
        </section>
      </div>

      {/* Recent Incidents Summary Table */}
      <section className="gov-card p-4 overflow-x-auto">
        <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
          <h2 className="text-sm font-bold text-navy-950">Recent Safety Incidents</h2>
          <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
            Open Incident Registry
          </Link>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-navy-50 text-slate-700 uppercase">
            <tr>
              <th className="px-3 py-2 font-semibold">Incident ID</th>
              <th className="px-3 py-2 font-semibold">Title</th>
              <th className="px-3 py-2 font-semibold">Category</th>
              <th className="px-3 py-2 font-semibold">Severity</th>
              <th className="px-3 py-2 font-semibold">Status</th>
              <th className="px-3 py-2 font-semibold">Reported</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {data.recent_incidents.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-slate-500">
                  No incidents recorded in your scope.
                </td>
              </tr>
            ) : (
              data.recent_incidents.map((inc) => (
                <tr key={inc.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2.5 font-semibold text-navy-900 whitespace-nowrap">
                    {inc.incident_number}
                    {inc.is_demo && (
                      <span className="ml-1.5 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                        Demo
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 font-medium text-slate-900">{inc.title}</td>
                  <td className="px-3 py-2.5 capitalize text-slate-700">{inc.category.replace(/_/g, ' ')}</td>
                  <td className="px-3 py-2.5">
                    <StatusBadge value={inc.severity} />
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge value={inc.status} />
                  </td>
                  <td className="px-3 py-2.5 text-slate-600">{new Date(inc.reported_at).toLocaleString()}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
