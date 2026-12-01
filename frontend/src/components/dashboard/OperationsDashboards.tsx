import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  HardHat,
  ListChecks,
  MapPin,
  Radio,
  ShieldAlert,
  ShieldCheck,
  Wrench,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { KpiCard } from '@/components/ui/KpiCard';
import { SimulatedBadge, StatusBadge } from '@/components/ui/StatusBadge';
import {
  EnvironmentalSnapshotCard,
  IncidentTrendChart,
  PriorityAlertsPanel,
} from './SharedDashboardSections';
import type {
  DashboardOverviewResponse,
  EnvironmentalOfficerSummary,
  SafetyOfficerSummary,
  SiteSupervisorSummary,
  WorkerSummary,
} from './types';

export function SafetyOfficerDashboard({
  data,
  summary,
}: {
  data: DashboardOverviewResponse;
  summary: SafetyOfficerSummary;
}) {
  return (
    <div className="space-y-6">
      {/* Safety Officer KPIs */}
      <section aria-label="Safety Operations KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="AI Alerts Pending Review"
          value={summary.ai_alerts_pending}
          subtext={`${summary.ai_alerts_simulated} simulated • ${summary.ai_alerts_uploaded} uploaded media`}
          icon={Camera}
          tone={summary.ai_alerts_pending > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="Pending Triage / Investigations"
          value={`${summary.pending_triage_count} / ${summary.open_investigations_count}`}
          subtext={`${summary.ppe_violation_incidents} PPE incidents in mine scope`}
          icon={AlertTriangle}
          tone={summary.pending_triage_count > 0 ? 'critical' : 'default'}
        />
        <KpiCard
          label="CAs Awaiting Verification"
          value={summary.pending_ca_verifications_count}
          subtext={`${data.kpis.overdue_corrective_actions} overdue in mine`}
          icon={ListChecks}
          tone={summary.pending_ca_verifications_count > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="Upcoming Safety Inspections"
          value={summary.safety_inspections_upcoming}
          subtext={`${summary.ai_alerts_confirmed} AI violations confirmed`}
          icon={ClipboardCheck}
        />
      </section>

      {/* AI Safety Vision Queue */}
      <section className="gov-card p-4 overflow-x-auto">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2.5">
          <div>
            <h2 className="text-sm font-bold text-navy-950">AI Safety Monitoring Alert Queue</h2>
            <p className="text-xs text-slate-600">
              Distinguishes simulated demonstration detections from uploaded CCTV / image inference
            </p>
          </div>
          <Link to="/ai-monitoring" className="gov-btn-primary text-xs">
            <Camera className="h-3.5 w-3.5" aria-hidden="true" />
            Review &amp; Escalate AI Alerts
          </Link>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-navy-50 text-slate-700 uppercase">
            <tr>
              <th className="px-3 py-2 font-semibold">Event Code</th>
              <th className="px-3 py-2 font-semibold">Camera / Zone</th>
              <th className="px-3 py-2 font-semibold">Violation Summary</th>
              <th className="px-3 py-2 font-semibold">Source</th>
              <th className="px-3 py-2 font-semibold text-right">Confidence</th>
              <th className="px-3 py-2 font-semibold">Review Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {summary.recent_ai_alerts.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-slate-500">
                  No AI safety events recorded yet.
                </td>
              </tr>
            ) : (
              summary.recent_ai_alerts.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy-900 whitespace-nowrap">
                    {ev.event_code}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-medium text-slate-900">{ev.camera_label || 'Uploaded Media'}</div>
                    <div className="text-[11px] text-slate-500">{ev.location_name || 'Mine Zone'}</div>
                  </td>
                  <td className="px-3 py-2.5 text-slate-800">{ev.violation_summary || ev.detected_classes.join(', ')}</td>
                  <td className="px-3 py-2.5 whitespace-nowrap">
                    {ev.source_type === 'demo_simulation' ? (
                      <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                        Simulated Demo
                      </span>
                    ) : (
                      <span className="rounded border border-emerald-300 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-bold uppercase text-emerald-800">
                        Uploaded AI
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right font-semibold tabular-nums">
                    {Math.round(ev.max_confidence * 100)}%
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge value={ev.review_status} />
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {/* Pending Triage + CAs Awaiting Verification */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <h2 className="text-sm font-bold text-navy-950">Hazards &amp; Incidents Awaiting Triage</h2>
            <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
              Investigate &amp; Assign
            </Link>
          </div>
          {summary.pending_triage_incidents.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">All reported hazards have been triaged.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.pending_triage_incidents.map((inc) => (
                <div key={inc.id} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-navy-950 truncate">
                      {inc.incident_number} — {inc.title}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Reporter: {inc.reporter_name || 'Personnel'} • {inc.location_name || 'Mine Portal'}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <StatusBadge value={inc.severity} />
                    <StatusBadge value={inc.status} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="gov-card p-4 lg:col-span-5">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <h2 className="text-sm font-bold text-navy-950">Remediation Evidence Ready to Verify</h2>
            <Link to="/corrective-actions" className="text-xs font-semibold text-navy-800 hover:underline">
              Verify Queue
            </Link>
          </div>
          {summary.pending_ca_verifications.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">No corrective actions waiting for verification.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.pending_ca_verifications.map((ca) => (
                <div key={ca.id} className="py-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-navy-950">{ca.action_code}</span>
                    <StatusBadge value={ca.priority} />
                  </div>
                  <div className="mt-0.5 text-slate-800">{ca.title}</div>
                  <div className="text-[11px] text-slate-500">
                    Submitted by {ca.assignee_name || 'Executor'}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Trends + Environmental Safety + Alerts */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <IncidentTrendChart data={data.safety_trends} />
        </div>
        <div className="lg:col-span-5">
          <PriorityAlertsPanel
            alerts={data.priority_alerts}
            activities={data.recent_activities}
            showAuditLink={false}
            title="Safety Alerts & Recent Incident Activity"
          />
        </div>
      </div>
    </div>
  );
}

export function EnvironmentalOfficerDashboard({
  data,
  summary,
}: {
  data: DashboardOverviewResponse;
  summary: EnvironmentalOfficerSummary;
}) {
  return (
    <div className="space-y-6">
      {/* Telemetry KPI Strip */}
      <section aria-label="Environmental Telemetry KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Sensor Network Health"
          value={`${summary.online_sensors} / ${summary.total_sensors}`}
          subtext={`${summary.offline_sensors} offline • ${summary.normal_sensors} normal`}
          icon={Radio}
          tone={summary.offline_sensors > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="Critical Threshold Breaches"
          value={summary.critical_sensors}
          subtext={`${summary.warning_sensors} warning sensor(s)`}
          icon={ShieldAlert}
          tone={summary.critical_sensors > 0 ? 'critical' : 'compliant'}
        />
        <KpiCard
          label="Open Gas / Env Incidents"
          value={summary.environmental_incidents_open}
          subtext="Gas exposure & environmental violations"
          icon={AlertTriangle}
          tone={summary.environmental_incidents_open > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="Pending Remediation Actions"
          value={summary.environmental_cas_pending}
          subtext="Ventilation & dust mitigation CAs"
          icon={ListChecks}
          tone={summary.environmental_cas_pending > 0 ? 'warning' : 'compliant'}
        />
      </section>

      {/* Active Threshold Violations Table */}
      <section className="gov-card p-4 overflow-x-auto">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2.5">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-status-critical" aria-hidden="true" />
            <div>
              <h2 className="text-sm font-bold text-navy-950">Active Environmental Threshold Violations</h2>
              <p className="text-xs text-slate-600">
                Acknowledge threshold breaches, escalate environmental incidents, or assign remediation CAs
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {data.kpis.environmental_is_simulated && <SimulatedBadge />}
            <Link to="/environmental" className="gov-btn-accent text-xs">
              Open Environmental Console
            </Link>
          </div>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-navy-50 text-slate-700 uppercase">
            <tr>
              <th className="px-3 py-2 font-semibold">Sensor</th>
              <th className="px-3 py-2 font-semibold">Zone / Location</th>
              <th className="px-3 py-2 font-semibold">Parameter</th>
              <th className="px-3 py-2 font-semibold text-right">Latest Reading</th>
              <th className="px-3 py-2 font-semibold">Severity</th>
              <th className="px-3 py-2 font-semibold">Response State</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {summary.active_violations.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-slate-500">
                  All active environmental sensors are within statutory limits.
                </td>
              </tr>
            ) : (
              summary.active_violations.map((v) => (
                <tr key={v.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy-900 whitespace-nowrap">
                    {v.sensor_code}
                    <div className="font-sans text-[11px] font-normal text-slate-500">{v.name}</div>
                  </td>
                  <td className="px-3 py-2.5 text-slate-700">{v.location_name || 'Mine-Wide'}</td>
                  <td className="px-3 py-2.5 uppercase font-medium text-slate-900">
                    {v.parameter_type.replace(/_/g, ' ')}
                  </td>
                  <td className="px-3 py-2.5 text-right font-bold tabular-nums text-status-critical">
                    {v.latest_value} {v.unit}
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge value={v.latest_alert_level} />
                  </td>
                  <td className="px-3 py-2.5">
                    {v.latest_acknowledged ? (
                      <span className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold uppercase text-emerald-800">
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                        Acknowledged
                      </span>
                    ) : (
                      <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                        Action Needed
                      </span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {/* Offline Sensors Warning (if any) */}
      {summary.offline_sensor_list.length > 0 && (
        <section className="gov-card border-l-4 border-l-industrial-orange bg-amber-50/40 p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-bold text-amber-900 uppercase">
              Offline Telemetry Nodes Requiring Maintenance ({summary.offline_sensor_list.length})
            </h3>
            <Link to="/environmental" className="font-semibold text-navy-800 hover:underline">
              Inspect Sensors
            </Link>
          </div>
          <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
            {summary.offline_sensor_list.map((s) => (
              <div key={s.id} className="rounded border border-amber-200 bg-white p-2.5 flex items-center justify-between">
                <div>
                  <span className="font-mono font-semibold text-navy-900">{s.sensor_code}</span> — {s.name}
                  <div className="text-[11px] text-slate-500">{s.location_name || 'Mine Zone'}</div>
                </div>
                <StatusBadge value="offline" />
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Parameter Overview Chart + Env Incidents + Notifications */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">Latest Parameter Readings by Type</h2>
              <p className="text-xs text-slate-600">Average current telemetry across monitored sensors</p>
            </div>
            <Link to="/environmental" className="text-xs font-semibold text-navy-800 hover:underline">
              Time-Series Trends
            </Link>
          </div>
          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={summary.parameter_summary} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="parameter_type" tick={{ fontSize: 10, fill: '#475569' }} />
                <YAxis tick={{ fontSize: 11, fill: '#475569' }} />
                <Tooltip />
                <Bar dataKey="latest_avg" name="Latest Value" fill="#0F223D" radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <div className="lg:col-span-5">
          <PriorityAlertsPanel
            alerts={data.priority_alerts}
            activities={data.recent_activities}
            showAuditLink={false}
            title="Environmental Alerts & Sensor Notifications"
          />
        </div>
      </div>
    </div>
  );
}

export function SiteSupervisorDashboard({
  data,
  summary,
}: {
  data: DashboardOverviewResponse;
  summary: SiteSupervisorSummary;
}) {
  return (
    <div className="space-y-6">
      {/* Assigned Zone Header */}
      <section className="gov-card border-l-4 border-l-industrial-orange p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-3">
          <MapPin className="h-5 w-5 text-industrial-orange mt-0.5 shrink-0" aria-hidden="true" />
          <div>
            <div className="text-sm font-bold text-navy-950">
              {summary.assigned_location
                ? `Primary Zone: ${summary.assigned_location.name} (${summary.assigned_location.code})`
                : 'Assigned Operational Zone Overview'}
            </div>
            <p className="text-xs text-slate-600 capitalize">
              {summary.assigned_location
                ? `${summary.assigned_location.zone_type} zone • Risk Class: ${summary.assigned_location.risk_classification}`
                : 'Field Supervision Scope'}{' '}
              • {summary.active_workforce_count} Active Shift Personnel • {summary.mine_locations_count} Mine Zones
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/corrective-actions" className="gov-btn-primary text-xs">
            Submit Task Evidence
          </Link>
          <Link to="/inspections" className="gov-btn-secondary text-xs">
            Conduct Inspections
          </Link>
        </div>
      </section>

      {/* Supervisor Operational KPIs */}
      <section aria-label="Site Supervisor KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Worker Hazards to Review"
          value={summary.worker_hazards_awaiting_review_count}
          subtext="Move reported hazards to under review"
          icon={AlertTriangle}
          tone={summary.worker_hazards_awaiting_review_count > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="My Pending Actions"
          value={data.kpis.pending_corrective_actions}
          subtext={`${data.kpis.overdue_corrective_actions} overdue requiring immediate action`}
          icon={ListChecks}
          tone={data.kpis.overdue_corrective_actions > 0 ? 'critical' : 'warning'}
        />
        <KpiCard
          label="My Assigned Inspections"
          value={summary.assigned_inspections_pending}
          subtext="Scheduled & in-progress audits"
          icon={ClipboardCheck}
        />
        <KpiCard
          label="Equipment & Electrical Risks"
          value={summary.equipment_hazards_open}
          subtext={`${summary.active_workforce_count} active workforce on site`}
          icon={Wrench}
          tone={summary.equipment_hazards_open > 0 ? 'warning' : 'default'}
        />
      </section>

      {/* Worker Hazards Awaiting Review + My Assigned Corrective Actions */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">Worker Hazard Reports Awaiting Review</h2>
              <p className="text-xs text-slate-600">Review field hazards and escalate critical risks to Safety Officer</p>
            </div>
            <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
              Review Hazards
            </Link>
          </div>
          {summary.worker_hazards_awaiting_review.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">No worker hazards currently awaiting triage.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.worker_hazards_awaiting_review.map((h) => (
                <div key={h.id} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-navy-950 truncate">
                      {h.incident_number} — {h.title}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Reported by {h.reporter_name || 'Worker'} • {h.location_name || 'Mine Zone'}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <StatusBadge value={h.severity} />
                    <StatusBadge value={h.status} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="gov-card p-4 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">My Assigned Corrective Actions</h2>
              <p className="text-xs text-slate-600">Execute field fixes and attach completion evidence</p>
            </div>
            <Link to="/corrective-actions" className="text-xs font-semibold text-navy-800 hover:underline">
              Update Progress
            </Link>
          </div>
          {summary.assigned_actions.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">No corrective actions currently assigned to you.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.assigned_actions.map((ca) => (
                <div key={ca.id} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-navy-950 truncate">
                      {ca.action_code} — {ca.title}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Due {new Date(ca.due_date).toLocaleDateString()}
                      {ca.is_overdue && <span className="ml-1.5 font-bold text-status-critical">OVERDUE</span>}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <StatusBadge value={ca.priority} />
                    <StatusBadge value={ca.status} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Assigned Inspections + Zone Environment + Alerts */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <h2 className="text-sm font-bold text-navy-950">My Assigned Inspections</h2>
            <Link to="/inspections" className="text-xs font-semibold text-navy-800 hover:underline">
              Conduct Checklists
            </Link>
          </div>
          {summary.assigned_inspections.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">No inspections assigned to you.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.assigned_inspections.map((insp) => (
                <div key={insp.id} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-navy-950 truncate">
                      {insp.inspection_code} — {insp.title}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {insp.location_name || 'Mine Portal'} • Scheduled{' '}
                      {new Date(insp.scheduled_at).toLocaleDateString()}
                    </div>
                  </div>
                  <StatusBadge value={insp.status} />
                </div>
              ))}
            </div>
          )}
        </section>

        <div className="lg:col-span-6">
          <EnvironmentalSnapshotCard
            snapshot={data.environmental_snapshot}
            isSimulated={data.kpis.environmental_is_simulated}
            canOpenConsole
          />
        </div>
      </div>

      <PriorityAlertsPanel
        alerts={data.priority_alerts}
        activities={data.recent_activities}
        showAuditLink={false}
        title="Supervisor Shift Alerts & Zone Activity"
      />
    </div>
  );
}

export function WorkerDashboard({
  data,
  summary,
}: {
  data: DashboardOverviewResponse;
  summary: WorkerSummary;
}) {
  const { profile } = summary;
  return (
    <div className="space-y-6">
      {/* Personal Safety Profile Banner */}
      <section className="gov-card border-l-4 border-l-navy-900 p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div className="flex items-start gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded bg-navy-900 text-white">
              <HardHat className="h-6 w-6" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold text-navy-950">{profile.full_name}</h2>
                <span className="rounded border border-surface-border bg-surface-muted px-2 py-0.5 font-mono text-[11px] font-semibold text-navy-900">
                  {profile.employee_id}
                </span>
                <StatusBadge value={profile.medical_fitness_status} />
              </div>
              <p className="mt-1 text-xs text-slate-600">
                {profile.designation} • <span className="capitalize">{profile.shift} Shift</span> •{' '}
                {profile.mine_name || 'Assigned Mine'}
                {profile.department_name ? ` • ${profile.department_name}` : ''}
                {profile.location_name ? ` • ${profile.location_name}` : ''}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                Site Supervisor: <strong>{profile.supervisor_name || 'Shift Supervisor'}</strong>
                {profile.safety_training_valid_until
                  ? ` • Statutory Safety Training Valid Until: ${profile.safety_training_valid_until}`
                  : ''}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2 shrink-0">
            <Link to="/incidents" className="gov-btn-accent text-xs">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              Report Hazard / Unsafe Condition
            </Link>
            <Link to="/corrective-actions" className="gov-btn-primary text-xs">
              <ListChecks className="h-3.5 w-3.5" aria-hidden="true" />
              My Assigned Tasks ({data.kpis.pending_corrective_actions})
            </Link>
          </div>
        </div>
      </section>

      {/* Worker Personal KPI Strip */}
      <section aria-label="Personal Safety KPIs" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="My Reported Hazards"
          value={summary.my_incidents_total}
          subtext={`${summary.my_incidents_open} open • ${summary.my_incidents_resolved} resolved`}
          icon={AlertTriangle}
          tone={summary.my_incidents_open > 0 ? 'warning' : 'compliant'}
        />
        <KpiCard
          label="My Assigned Tasks"
          value={data.kpis.pending_corrective_actions}
          subtext={`${data.kpis.overdue_corrective_actions} overdue`}
          icon={ListChecks}
          tone={data.kpis.overdue_corrective_actions > 0 ? 'critical' : 'default'}
        />
        <KpiCard
          label="Mine Gas & Env Status"
          value={data.kpis.environmental_status.toUpperCase()}
          subtext={`${data.kpis.environmental_alerts} active zone advisory`}
          icon={Activity}
          tone={
            data.kpis.environmental_status === 'critical'
              ? 'critical'
              : data.kpis.environmental_status === 'warning'
                ? 'warning'
                : 'compliant'
          }
        />
        <KpiCard
          label="Safety Notifications"
          value={data.priority_alerts.filter((a) => !a.is_read).length}
          subtext={`${data.priority_alerts.length} recent advisories & updates`}
          icon={ShieldCheck}
        />
      </section>

      {/* My Submitted Hazard Reports + My Assigned Safety Tasks */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-7 overflow-x-auto">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">My Submitted Hazard &amp; Incident Reports</h2>
              <p className="text-xs text-slate-600">Live progress from submission through resolution</p>
            </div>
            <Link to="/incidents" className="text-xs font-semibold text-navy-800 hover:underline">
              Submit / Track Reports
            </Link>
          </div>
          <table className="w-full text-left text-xs">
            <thead className="bg-navy-50 text-slate-700 uppercase">
              <tr>
                <th className="px-3 py-2 font-semibold">Report ID</th>
                <th className="px-3 py-2 font-semibold">Hazard Title</th>
                <th className="px-3 py-2 font-semibold">Severity</th>
                <th className="px-3 py-2 font-semibold">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-border">
              {summary.my_recent_reports.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-3 py-6 text-center text-slate-500">
                    You have not reported any hazards yet.
                  </td>
                </tr>
              ) : (
                summary.my_recent_reports.map((inc) => (
                  <tr key={inc.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2.5 font-mono font-semibold text-navy-900 whitespace-nowrap">
                      {inc.incident_number}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="font-medium text-slate-900">{inc.title}</div>
                      <div className="text-[11px] text-slate-500">{inc.location_name || 'Mine Zone'}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge value={inc.severity} />
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge value={inc.status} />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </section>

        <section className="gov-card p-4 lg:col-span-5">
          <div className="mb-3 flex items-center justify-between border-b border-surface-border pb-2.5">
            <div>
              <h2 className="text-sm font-bold text-navy-950">My Assigned Safety Tasks</h2>
              <p className="text-xs text-slate-600">Tasks assigned personally to your account</p>
            </div>
            <Link to="/corrective-actions" className="text-xs font-semibold text-navy-800 hover:underline">
              Open Tasks
            </Link>
          </div>
          {summary.my_assigned_tasks.length === 0 ? (
            <p className="py-5 text-center text-xs text-slate-500">No tasks currently assigned to you.</p>
          ) : (
            <div className="divide-y divide-surface-border">
              {summary.my_assigned_tasks.map((t) => (
                <div key={t.id} className="py-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-navy-900">{t.action_code}</span>
                    <StatusBadge value={t.status} />
                  </div>
                  <div className="mt-0.5 font-medium text-slate-900">{t.title}</div>
                  <div className="text-[11px] text-slate-500">
                    Due {new Date(t.due_date).toLocaleDateString()}
                    {t.is_overdue && <span className="ml-1.5 font-bold text-status-critical">OVERDUE</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Coal Mine Safety Instructions + Personal Notifications */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-6">
          <div className="mb-3 flex items-center gap-2 border-b border-surface-border pb-2.5">
            <ShieldCheck className="h-4 w-4 text-status-compliant" aria-hidden="true" />
            <h2 className="text-sm font-bold text-navy-950">Mandatory Shift Safety Instructions</h2>
          </div>
          <ul className="space-y-2.5 text-xs text-slate-700">
            {summary.safety_instructions.map((tip, idx) => (
              <li key={idx} className="flex items-start gap-2 rounded border border-surface-border bg-surface-muted p-2.5">
                <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-navy-900 text-[10px] font-bold text-white">
                  {idx + 1}
                </span>
                <span>{tip}</span>
              </li>
            ))}
          </ul>
        </section>

        <div className="lg:col-span-6">
          <PriorityAlertsPanel
            alerts={data.priority_alerts}
            activities={[]}
            showAuditLink={false}
            title="My Safety Notifications & Hazard Updates"
          />
        </div>
      </div>
    </div>
  );
}
