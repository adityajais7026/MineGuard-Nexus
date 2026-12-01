import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  ListChecks,
  ShieldAlert,
  Users,
} from 'lucide-react';
import { KpiCard } from '@/components/ui/KpiCard';
import { StatusBadge } from '@/components/ui/StatusBadge';
import { ROLE_LABELS } from '@/types';
import {
  ComplianceBreakdownCard,
  DepartmentPerformanceTable,
  EnvironmentalSnapshotCard,
  IncidentTrendChart,
  PriorityAlertsPanel,
} from './SharedDashboardSections';
import type {
  ComplianceOfficerSummary,
  DashboardOverviewResponse,
  MineManagerSummary,
  SuperAdminSummary,
} from './types';

export function SuperAdminDashboard({
  data,
  summary,
  onSelectMine,
}: {
  data: DashboardOverviewResponse;
  summary: SuperAdminSummary;
  onSelectMine: (mineId: string) => void;
}) {
  return (
    <div className="space-y-6">
      {/* Platform KPI Strip */}
      <section aria-label="Platform-Wide KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Configured Mines"
          value={summary.total_mines}
          subtext={`${summary.total_departments} departments • ${summary.total_locations} zones`}
          icon={Building2}
          tone="default"
        />
        <KpiCard
          label="Platform Users"
          value={summary.total_users}
          subtext={`${summary.active_users} active • ${summary.inactive_users} inactive`}
          icon={Users}
          tone="default"
        />
        <KpiCard
          label="Open / Critical Incidents"
          value={`${summary.open_incidents} / ${summary.critical_incidents}`}
          subtext={`${summary.resolved_incidents} resolved • ${summary.total_incidents} total`}
          icon={AlertTriangle}
          tone={summary.critical_incidents > 0 ? 'critical' : 'warning'}
        />
        <KpiCard
          label="AI & Environmental Alerts"
          value={summary.active_ai_alerts + summary.environmental_violations}
          subtext={`${summary.active_ai_alerts} AI pending • ${summary.environmental_violations} env breaches (${summary.offline_sensors} offline)`}
          icon={ShieldAlert}
          tone={summary.environmental_violations > 0 ? 'critical' : 'warning'}
        />
      </section>

      {/* Secondary Governance Strip */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiCard
          label="Platform Compliance Rate"
          value={`${data.kpis.compliance_percentage}%`}
          subtext={`${summary.compliance_summary.non_compliant} non-compliant • ${summary.compliance_summary.expired} expired`}
          icon={FileCheck2}
          tone={data.kpis.compliance_percentage >= 75 ? 'compliant' : 'warning'}
        />
        <KpiCard
          label="Pending Inspections"
          value={summary.pending_inspections}
          subtext="Scheduled & in-progress across mines"
          icon={ClipboardCheck}
        />
        <KpiCard
          label="Overdue Corrective Actions"
          value={summary.overdue_corrective_actions}
          subtext={`${data.kpis.pending_corrective_actions} total pending actions`}
          icon={ListChecks}
          tone={summary.overdue_corrective_actions > 0 ? 'critical' : 'compliant'}
        />
      </section>

      {/* Role Distribution Pills + Quick Admin Actions */}
      <section className="gov-card p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xs font-bold uppercase tracking-wider text-navy-950">
            Users by RBAC Role
          </h2>
          <div className="mt-2 flex flex-wrap gap-2">
            {Object.entries(summary.users_by_role).map(([roleCode, cnt]) => (
              <span
                key={roleCode}
                className="inline-flex items-center gap-1.5 rounded border border-surface-border bg-surface-muted px-2.5 py-1 text-xs"
              >
                <span className="font-medium text-slate-700">{ROLE_LABELS[roleCode] || roleCode}:</span>
                <span className="font-bold text-navy-950 tabular-nums">{cnt}</span>
              </span>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/admin" className="gov-btn-primary text-xs">
            Manage Mines &amp; Users
          </Link>
          <Link to="/audit" className="gov-btn-secondary text-xs">
            Immutable Audit Log
          </Link>
          <Link to="/reports" className="gov-btn-secondary text-xs">
            Governance Reports
          </Link>
        </div>
      </section>

      {/* Multi-Mine Governance Comparison Table */}
      <section className="gov-card p-4 overflow-x-auto">
        <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
          <div>
            <h2 className="text-sm font-bold text-navy-950">Multi-Mine Operational Overview</h2>
            <p className="text-xs text-slate-600">
              Click any mine to filter the platform dashboard to that site
            </p>
          </div>
          <Link to="/admin" className="text-xs font-semibold text-navy-800 hover:underline">
            Configure Mines
          </Link>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-navy-50 text-slate-700 uppercase">
            <tr>
              <th className="px-3 py-2 font-semibold">Mine Site</th>
              <th className="px-3 py-2 font-semibold">Type / Region</th>
              <th className="px-3 py-2 font-semibold text-right">Depts / Zones</th>
              <th className="px-3 py-2 font-semibold text-right">Workforce</th>
              <th className="px-3 py-2 font-semibold text-right">Open (Crit)</th>
              <th className="px-3 py-2 font-semibold text-right">Compliance</th>
              <th className="px-3 py-2 font-semibold text-right">Env Alerts</th>
              <th className="px-3 py-2 font-semibold text-right">Overdue CAs</th>
              <th className="px-3 py-2 font-semibold text-right">Drill-Down</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {summary.mines_overview.map((m) => (
              <tr key={m.id} className="hover:bg-slate-50">
                <td className="px-3 py-2.5 font-semibold text-navy-950">
                  <div>
                    {m.name}{' '}
                    {m.is_demo && (
                      <span className="ml-1 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                        DEMO
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-[11px] font-normal text-slate-500">{m.code}</div>
                </td>
                <td className="px-3 py-2.5 capitalize text-slate-700">
                  {m.mine_type} • {m.district}, {m.state}
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  {m.departments} / {m.locations}
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">{m.workers}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  <span className="font-semibold text-slate-900">{m.open_incidents}</span>{' '}
                  {m.critical_incidents > 0 && (
                    <span className="text-status-critical font-bold">({m.critical_incidents})</span>
                  )}
                </td>
                <td className="px-3 py-2.5 text-right font-semibold tabular-nums">{m.compliance_pct}%</td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  <span className={m.env_alerts > 0 ? 'font-bold text-status-critical' : 'text-slate-600'}>
                    {m.env_alerts}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  <span className={m.overdue_actions > 0 ? 'font-bold text-status-critical' : 'text-slate-600'}>
                    {m.overdue_actions}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => onSelectMine(m.id)}
                    className="gov-btn-secondary px-2 py-1 text-[11px]"
                  >
                    Inspect
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* Trends + Compliance + Audit Feed */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <IncidentTrendChart data={data.safety_trends} />
        </div>
        <div className="lg:col-span-5">
          <ComplianceBreakdownCard counts={summary.compliance_summary} />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <PriorityAlertsPanel
            alerts={data.priority_alerts}
            activities={data.recent_activities}
            showAuditLink
            title="Platform Priority Alerts & Immutable Audit Feed"
          />
        </div>
        <div className="lg:col-span-5">
          <EnvironmentalSnapshotCard
            snapshot={data.environmental_snapshot}
            isSimulated={data.kpis.environmental_is_simulated}
            canOpenConsole
          />
        </div>
      </div>
    </div>
  );
}

export function MineManagerDashboard({
  data,
  summary,
}: {
  data: DashboardOverviewResponse;
  summary: MineManagerSummary;
}) {
  return (
    <div className="space-y-6">
      {/* Mine Command Banner */}
      {summary.mine && (
        <section className="gov-card border-l-4 border-l-navy-900 p-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs font-bold text-navy-800">{summary.mine.code}</span>
              <span className="text-sm font-bold text-navy-950">{summary.mine.name}</span>
              {summary.mine.is_demo && (
                <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                  DEMO MINE
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-slate-600 capitalize">
              {summary.mine.mine_type} Operation • {summary.mine.district}, {summary.mine.state}
              {summary.mine.license_number ? ` • License: ${summary.mine.license_number}` : ''} •{' '}
              {summary.total_departments} Departments • {summary.total_locations} Operational Zones
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link to="/corrective-actions" className="gov-btn-primary text-xs">
              Verify Corrective Actions ({summary.pending_verifications_count})
            </Link>
            <Link to="/reports" className="gov-btn-secondary text-xs">
              Executive Reports
            </Link>
          </div>
        </section>
      )}

      {/* Mine Executive KPIs */}
      <section aria-label="Mine Executive KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Active & Critical Incidents"
          value={data.kpis.active_incidents}
          subtext={`${data.kpis.critical_alerts} critical • ${data.kpis.resolved_incidents} resolved`}
          icon={AlertTriangle}
          tone={data.kpis.critical_alerts > 0 ? 'critical' : 'warning'}
        />
        <KpiCard
          label="CA Completion Rate"
          value={`${summary.ca_completion_rate_pct}%`}
          subtext={`${summary.ca_completed}/${summary.ca_total} verified • ${data.kpis.overdue_corrective_actions} overdue`}
          icon={ListChecks}
          tone={data.kpis.overdue_corrective_actions > 0 ? 'critical' : 'compliant'}
        />
        <KpiCard
          label="Mine Compliance Rate"
          value={`${data.kpis.compliance_percentage}%`}
          subtext={`${summary.compliance_breakdown.non_compliant} non-compliant • ${summary.compliance_breakdown.expired} expired`}
          icon={FileCheck2}
          tone={data.kpis.compliance_percentage >= 75 ? 'compliant' : 'warning'}
        />
        <KpiCard
          label="Environmental Risk Status"
          value={data.kpis.environmental_status.toUpperCase()}
          subtext={`${data.kpis.environmental_alerts} active threshold alert(s) • ${data.kpis.total_workers} workforce`}
          icon={Activity}
          tone={
            data.kpis.environmental_status === 'critical'
              ? 'critical'
              : data.kpis.environmental_status === 'warning'
                ? 'warning'
                : 'compliant'
          }
        />
      </section>

      {/* Pending Verifications & Overdue Escalations */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">Pending Management Verification</h2>
              <p className="text-xs text-slate-600">Corrective actions with field evidence awaiting sign-off</p>
            </div>
            <Link to="/corrective-actions" className="text-xs font-semibold text-navy-800 hover:underline">
              Review All
            </Link>
          </div>
          {summary.pending_verifications.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">No corrective actions awaiting verification.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.pending_verifications.map((ca) => (
                <div key={ca.id} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-navy-950 truncate">
                      {ca.action_code} — {ca.title}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Assignee: {ca.assignee_name || 'Unassigned'} • Due {new Date(ca.due_date).toLocaleDateString()}
                    </div>
                  </div>
                  <StatusBadge value={ca.priority} />
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="gov-card p-4 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">Overdue Actions &amp; High-Priority Risks</h2>
              <p className="text-xs text-slate-600">Escalated deadlines requiring immediate intervention</p>
            </div>
            <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
              Incident Registry
            </Link>
          </div>
          <div className="space-y-2.5">
            {summary.overdue_actions.slice(0, 3).map((ca) => (
              <div key={ca.id} className="rounded border border-red-200 bg-status-critical-bg p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-status-critical">OVERDUE • {ca.action_code}</span>
                  <StatusBadge value={ca.priority} />
                </div>
                <div className="mt-0.5 font-medium text-slate-900">{ca.title}</div>
                <div className="text-[11px] text-slate-600">
                  Assigned to {ca.assignee_name || 'Staff'} • Due {new Date(ca.due_date).toLocaleDateString()}
                </div>
              </div>
            ))}
            {summary.high_priority_risks.slice(0, 3).map((inc) => (
              <div key={inc.id} className="rounded border border-surface-border bg-surface-muted p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-navy-950">{inc.incident_number}</span>
                  <div className="flex items-center gap-1.5">
                    <StatusBadge value={inc.severity} />
                    <StatusBadge value={inc.status} />
                  </div>
                </div>
                <div className="mt-0.5 text-slate-800">{inc.title}</div>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Department Performance + Compliance + Trends */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <DepartmentPerformanceTable rows={data.department_performance} />
        </div>
        <div className="lg:col-span-5">
          <ComplianceBreakdownCard counts={summary.compliance_breakdown} />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <IncidentTrendChart data={data.safety_trends} />
        </div>
        <div className="lg:col-span-5">
          <PriorityAlertsPanel
            alerts={data.priority_alerts}
            activities={data.recent_activities}
            showAuditLink
            title="Management Alerts & Mine Audit Log"
          />
        </div>
      </div>

      {/* Inspection Summary Strip */}
      <section className="gov-card p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-4">
          <span className="font-bold uppercase text-navy-950">Inspection Progress:</span>
          <span>Total: <strong>{summary.inspection_summary.total}</strong></span>
          <span>Scheduled: <strong>{summary.inspection_summary.scheduled}</strong></span>
          <span>In Progress: <strong>{summary.inspection_summary.in_progress}</strong></span>
          <span>Completed: <strong>{summary.inspection_summary.completed}</strong></span>
          <span className="text-status-critical">
            Violations Found: <strong>{summary.inspection_summary.violations_found}</strong>
          </span>
        </div>
        <Link to="/inspections" className="font-semibold text-navy-800 hover:underline">
          View Inspections
        </Link>
      </section>
    </div>
  );
}

export function ComplianceOfficerDashboard({
  data,
  summary,
}: {
  data: DashboardOverviewResponse;
  summary: ComplianceOfficerSummary;
}) {
  const nonCompliantAndExpired = summary.status_counts.non_compliant + summary.status_counts.expired;
  return (
    <div className="space-y-6">
      {/* Compliance KPI Strip */}
      <section aria-label="Regulatory Compliance KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Overall Compliance Rate"
          value={`${data.kpis.compliance_percentage}%`}
          subtext={`${summary.status_counts.compliant} of ${summary.total_records} records compliant`}
          icon={FileCheck2}
          tone={data.kpis.compliance_percentage >= 80 ? 'compliant' : 'warning'}
        />
        <KpiCard
          label="Non-Compliant / Expired"
          value={nonCompliantAndExpired}
          subtext={`${summary.status_counts.non_compliant} non-compliant • ${summary.status_counts.expired} expired`}
          icon={ShieldAlert}
          tone={nonCompliantAndExpired > 0 ? 'critical' : 'compliant'}
        />
        <KpiCard
          label="Overdue / Upcoming Deadlines"
          value={`${summary.overdue_deadlines_count} / ${summary.upcoming_deadlines_count}`}
          subtext={`${summary.status_counts.pending_evidence} pending evidence • ${summary.status_counts.under_review} under review`}
          icon={AlertTriangle}
          tone={summary.overdue_deadlines_count > 0 ? 'critical' : 'warning'}
        />
        <KpiCard
          label="Inspections & Findings"
          value={summary.inspections_scheduled}
          subtext={`${summary.inspections_with_violations} with violations • ${summary.total_violation_findings} findings`}
          icon={ClipboardCheck}
          tone={summary.inspections_with_violations > 0 ? 'warning' : 'default'}
        />
      </section>

      {/* Secondary Compliance CA Strip */}
      <section className="gov-card p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-5">
          <span>
            Statutory Requirements Catalog: <strong>{summary.total_requirements}</strong>
          </span>
          <span>
            Compliance / Inspection CAs Open: <strong>{summary.compliance_cas_open}</strong>
          </span>
          <span className="text-navy-900">
            CAs Awaiting Verification: <strong>{summary.compliance_cas_awaiting_verification}</strong>
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/compliance" className="gov-btn-primary text-xs">
            Review Evidence
          </Link>
          <Link to="/inspections" className="gov-btn-secondary text-xs">
            Schedule Inspection
          </Link>
          <Link to="/corrective-actions" className="gov-btn-secondary text-xs">
            Verify Actions
          </Link>
        </div>
      </section>

      {/* Actionable Compliance Table + Status Breakdown */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-8 overflow-x-auto">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">
                Actionable Regulatory Filings (Expired, Non-Compliant &amp; Pending Review)
              </h2>
              <p className="text-xs text-slate-600">
                DGMS, CMR 2017, Mines Act 1952, MoEFCC &amp; CPCB simulated compliance requirements
              </p>
            </div>
            <Link to="/compliance" className="text-xs font-semibold text-navy-800 hover:underline">
              Open Register
            </Link>
          </div>
          <table className="w-full text-left text-xs">
            <thead className="bg-navy-50 text-slate-700 uppercase">
              <tr>
                <th className="px-3 py-2 font-semibold">Code</th>
                <th className="px-3 py-2 font-semibold">Requirement</th>
                <th className="px-3 py-2 font-semibold">Department</th>
                <th className="px-3 py-2 font-semibold">Status</th>
                <th className="px-3 py-2 font-semibold">Expiry / Due</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-border">
              {summary.actionable_records.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                    All statutory requirements in scope are currently compliant.
                  </td>
                </tr>
              ) : (
                summary.actionable_records.map((rec) => (
                  <tr key={rec.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2.5 font-mono font-semibold text-navy-900 whitespace-nowrap">
                      {rec.requirement_code}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="font-medium text-slate-900">{rec.requirement_title}</div>
                      <div className="text-[11px] text-slate-500">{rec.regulatory_category}</div>
                    </td>
                    <td className="px-3 py-2.5 text-slate-700">{rec.department_name || 'Mine-Wide'}</td>
                    <td className="px-3 py-2.5">
                      <StatusBadge value={rec.status} />
                    </td>
                    <td className="px-3 py-2.5 text-slate-600 whitespace-nowrap">
                      {rec.expiry_date || rec.next_review_date || '—'}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </section>

        <div className="space-y-5 lg:col-span-4">
          <ComplianceBreakdownCard counts={summary.status_counts} />
          <div className="gov-card p-4 text-xs text-slate-600 flex items-start gap-2.5">
            <CheckCircle2 className="h-4 w-4 text-navy-800 shrink-0 mt-0.5" aria-hidden="true" />
            <span>
              <strong>RBAC Scope Notice:</strong> Compliance Officer view focuses on statutory registers,
              inspection findings, corrective-action verification, and audit trails. Live gas sensor controls
              remain scoped to Environmental Officers.
            </span>
          </div>
        </div>
      </div>

      {/* Department Compliance + Audit Feed */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <DepartmentPerformanceTable rows={data.department_performance} />
        </div>
        <div className="lg:col-span-5">
          <PriorityAlertsPanel
            alerts={data.priority_alerts}
            activities={data.recent_activities}
            showAuditLink
            title="Compliance Notifications & Audit Activity"
          />
        </div>
      </div>
    </div>
  );
}
