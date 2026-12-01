import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { AlertTriangle, Camera, Info } from 'lucide-react';
import { api } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { ROLE_LABELS, type Mine } from '@/types';
import {
  ComplianceOfficerDashboard,
  MineManagerDashboard,
  SuperAdminDashboard,
} from '@/components/dashboard/ExecutiveDashboards';
import {
  EnvironmentalOfficerDashboard,
  SafetyOfficerDashboard,
  SiteSupervisorDashboard,
  WorkerDashboard,
} from '@/components/dashboard/OperationsDashboards';
import type { DashboardOverviewResponse, DataScope } from '@/components/dashboard/types';

const ROLE_DASHBOARD_TITLES: Record<string, string> = {
  super_admin: 'Platform Command & Multi-Mine Governance',
  mine_manager: 'Mine Governance & Executive Operations',
  safety_officer: 'Safety Operations & AI Vision Command',
  environmental_officer: 'Environmental & Gas Telemetry Console',
  compliance_officer: 'Regulatory Compliance & Inspection Oversight',
  site_supervisor: 'Field Supervision & Zone Operations',
  worker: 'Personal Safety & Hazard Reporting Portal',
};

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
      return (await api.get<DashboardOverviewResponse>(`/dashboard/overview?${params}`)).data;
    },
  });

  if (isLoading) {
    return (
      <div className="gov-card p-6 text-sm text-slate-600">
        Loading operational governance data...
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="gov-card border-red-300 bg-status-critical-bg p-6 text-sm text-status-critical">
        Failed to retrieve dashboard telemetry from backend API.
      </div>
    );
  }

  const { data_breakdown, role_summary } = data;
  const primaryRoleCode = data.primary_role || user?.roles[0] || 'worker';
  const primaryRoleLabel = ROLE_LABELS[primaryRoleCode] || primaryRoleCode;
  const headerTitle = ROLE_DASHBOARD_TITLES[primaryRoleCode] || 'Governance & Compliance Overview';

  const selectedMineObj = mines.find((m) => m.id === mineFilter);
  const scopeLabel = isSuperAdmin
    ? selectedMineObj
      ? `${selectedMineObj.name} (${selectedMineObj.code})`
      : 'All Configured Mines'
    : user?.mine_name || 'Assigned Mine';

  return (
    <div className="space-y-6">
      <PageHeader
        title={headerTitle}
        description={`Role View: ${primaryRoleLabel} | Scope: ${scopeLabel}`}
        actions={
          <div className="flex flex-wrap gap-2">
            {hasPermission('incidents:create') && primaryRoleCode !== 'worker' && (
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

      {/* Scope Controls Bar (Super Admin Mine Drill-down & Operational/Demo Dataset Filter) */}
      {(isSuperAdmin || data_breakdown?.has_demo_data) && (
        <section
          aria-label="Dashboard Scope Filters"
          className="gov-card flex flex-wrap items-center justify-between gap-3 px-4 py-3"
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
                  className="gov-input w-64 py-1 text-xs"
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
                className="gov-input w-48 py-1 text-xs"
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
                DEMO DATA ACTIVE ({data_breakdown.demo_incidents} demo vs {data_breakdown.operational_incidents}{' '}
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

      {/* Render Role-Specific Dashboard */}
      {role_summary.role === 'super_admin' && (
        <SuperAdminDashboard
          data={data}
          summary={role_summary}
          onSelectMine={(id) => setMineFilter(id)}
        />
      )}
      {role_summary.role === 'mine_manager' && (
        <MineManagerDashboard data={data} summary={role_summary} />
      )}
      {role_summary.role === 'safety_officer' && (
        <SafetyOfficerDashboard data={data} summary={role_summary} />
      )}
      {role_summary.role === 'environmental_officer' && (
        <EnvironmentalOfficerDashboard data={data} summary={role_summary} />
      )}
      {role_summary.role === 'compliance_officer' && (
        <ComplianceOfficerDashboard data={data} summary={role_summary} />
      )}
      {role_summary.role === 'site_supervisor' && (
        <SiteSupervisorDashboard data={data} summary={role_summary} />
      )}
      {role_summary.role === 'worker' && (
        <WorkerDashboard data={data} summary={role_summary} />
      )}
    </div>
  );
}
