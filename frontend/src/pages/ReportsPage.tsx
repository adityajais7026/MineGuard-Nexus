import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ClipboardCheck,
  Database,
  Download,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  Info,
  ListChecks,
  RotateCcw,
} from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api, extractErrorMessage, getAccessToken, getApiUrl } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { KpiCard } from '@/components/ui/KpiCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { SimulatedBadge, StatusBadge } from '@/components/ui/StatusBadge';
import type { Mine } from '@/types';

type DataScope = 'all' | 'operational' | 'demo';

interface CountItem {
  name: string;
  count: number;
}

interface AnalyticsData {
  incidents_by_category: CountItem[];
  incidents_by_severity: CountItem[];
  incidents_by_status: CountItem[];
  corrective_actions_by_status: CountItem[];
  compliance_by_status: CountItem[];
  inspections_by_status: CountItem[];
  environmental_alerts_breakdown: CountItem[];
  ai_events_by_review_status: CountItem[];
  totals: {
    incidents: number;
    open_incidents: number;
    corrective_actions: number;
    overdue_actions: number;
    compliance_records: number;
    compliance_rate_pct: number;
    inspections: number;
    ai_events: number;
    environmental_readings: number;
  };
  real_vs_demo: {
    incidents: { operational: number; demo: number };
    corrective_actions: { operational: number; demo: number };
    compliance_records: { operational: number; demo: number };
    inspections: { operational: number; demo: number };
    ai_events: { operational: number; demo: number };
    environmental_readings: { operational: number; simulated: number };
  };
  has_demo_data: boolean;
  applied_filters: {
    mine_id: string | null;
    data_scope: DataScope;
    date_from: string | null;
    date_to: string | null;
  };
}

function formatAxisLabel(value: string): string {
  return value.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function ReportsPage() {
  const { user, hasPermission } = useAuth();
  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;

  const [mineFilter, setMineFilter] = useState('');
  const [dataScope, setDataScope] = useState<DataScope>('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const dateRangeInvalid = Boolean(dateFrom && dateTo && dateFrom > dateTo);

  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
    enabled: isSuperAdmin,
  });

  const buildFilterParams = (extra?: Record<string, string>) => {
    const params = new URLSearchParams();
    if (extra) {
      Object.entries(extra).forEach(([k, v]) => params.set(k, v));
    }
    params.set('data_scope', dataScope);
    if (isSuperAdmin && mineFilter) params.set('mine_id', mineFilter);
    if (dateFrom) params.set('date_from', dateFrom);
    if (dateTo) params.set('date_to', dateTo);
    return params.toString();
  };

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['analytics-summary', mineFilter, dataScope, dateFrom, dateTo],
    queryFn: async () => {
      const qs = buildFilterParams();
      return (await api.get<AnalyticsData>(`/reports/analytics?${qs}`)).data;
    },
    enabled: !dateRangeInvalid,
  });

  async function handleDownload(key: string, endpointPath: string, fallbackFilename: string) {
    if (dateRangeInvalid) return;
    setExportError(null);
    setDownloadingKey(key);
    try {
      const token = getAccessToken();
      const res = await fetch(getApiUrl(endpointPath), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        let msg = `Export failed (HTTP ${res.status})`;
        try {
          const body = await res.json();
          if (body?.detail) msg = String(body.detail);
        } catch {
          // keep status message
        }
        setExportError(msg);
        return;
      }
      const blob = await res.blob();
      const cd = res.headers.get('Content-Disposition') || '';
      const match = cd.match(/filename="([^"]+)"/);
      const filename = match?.[1] || fallbackFilename;

      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(extractErrorMessage(err));
    } finally {
      setDownloadingKey(null);
    }
  }

  const resetFilters = () => {
    setMineFilter('');
    setDataScope('all');
    setDateFrom('');
    setDateTo('');
    setExportError(null);
  };

  const renderChartCard = (title: string, subtitle: string, rows: CountItem[], barFill: string) => {
    const formatted = rows.map((r) => ({ ...r, label: formatAxisLabel(r.name) }));
    return (
      <section className="gov-card p-4">
        <div className="border-b border-surface-border pb-2 mb-3">
          <h2 className="text-sm font-bold text-navy-950">{title}</h2>
          <p className="text-xs text-slate-600">{subtitle}</p>
        </div>
        {formatted.length === 0 ? (
          <div className="flex h-56 items-center justify-center rounded border border-dashed border-surface-border bg-slate-50 text-xs text-slate-500">
            No records available in the active filter scope.
          </div>
        ) : (
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={formatted} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 10, fill: '#475569' }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#475569' }} />
                <Tooltip />
                <Bar dataKey="count" name="Records" fill={barFill} radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>
    );
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Analytics & Governance Reports"
        description="Operational statistics, statutory compliance breakdowns, real-vs-demo dataset separation, and downloadable CSV / PDF governance reports."
        actions={
          hasPermission('reports:export') && (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={downloadingKey !== null || dateRangeInvalid}
                onClick={() =>
                  handleDownload(
                    'csv-incidents',
                    `/reports/export/csv?${buildFilterParams({ dataset: 'incidents' })}`,
                    `mineguard_incidents_${dataScope}.csv`
                  )
                }
                className="gov-btn-secondary text-xs disabled:opacity-50"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                {downloadingKey === 'csv-incidents' ? 'Exporting...' : 'Incidents CSV'}
              </button>
              <button
                type="button"
                disabled={downloadingKey !== null || dateRangeInvalid}
                onClick={() =>
                  handleDownload(
                    'csv-compliance',
                    `/reports/export/csv?${buildFilterParams({ dataset: 'compliance' })}`,
                    `mineguard_compliance_${dataScope}.csv`
                  )
                }
                className="gov-btn-secondary text-xs disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                {downloadingKey === 'csv-compliance' ? 'Exporting...' : 'Compliance CSV'}
              </button>
              <button
                type="button"
                disabled={downloadingKey !== null || dateRangeInvalid}
                onClick={() =>
                  handleDownload(
                    'csv-actions',
                    `/reports/export/csv?${buildFilterParams({ dataset: 'corrective_actions' })}`,
                    `mineguard_corrective_actions_${dataScope}.csv`
                  )
                }
                className="gov-btn-secondary text-xs disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                {downloadingKey === 'csv-actions' ? 'Exporting...' : 'Actions CSV'}
              </button>
              <button
                type="button"
                disabled={downloadingKey !== null || dateRangeInvalid}
                onClick={() =>
                  handleDownload(
                    'csv-environmental',
                    `/reports/export/csv?${buildFilterParams({ dataset: 'environmental' })}`,
                    `mineguard_environmental_${dataScope}.csv`
                  )
                }
                className="gov-btn-secondary text-xs disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                {downloadingKey === 'csv-environmental' ? 'Exporting...' : 'Telemetry CSV'}
              </button>
              <button
                type="button"
                disabled={downloadingKey !== null || dateRangeInvalid}
                onClick={() =>
                  handleDownload(
                    'pdf-governance',
                    `/reports/export/pdf?${buildFilterParams()}`,
                    `mineguard_governance_report_${dataScope}.pdf`
                  )
                }
                className="gov-btn-primary text-xs disabled:opacity-50"
              >
                <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                {downloadingKey === 'pdf-governance' ? 'Generating PDF...' : 'Export Governance PDF'}
              </button>
            </div>
          )
        }
      />

      {exportError && (
        <div
          role="alert"
          className="gov-card border-l-4 border-l-status-critical bg-status-critical-bg p-3 text-xs text-status-critical"
        >
          {exportError}
        </div>
      )}

      {/* Filter Bar */}
      <section className="gov-card p-4" aria-label="Analytics Scope Filters">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-5 items-end">
          <div>
            <label htmlFor="report-data-scope" className="gov-label">
              Dataset Scope
            </label>
            <select
              id="report-data-scope"
              value={dataScope}
              onChange={(e) => setDataScope(e.target.value as DataScope)}
              className="gov-input"
            >
              <option value="all">All Records (Operational + Demo)</option>
              <option value="operational">Operational Records Only</option>
              <option value="demo">Demonstration Records Only</option>
            </select>
          </div>

          {isSuperAdmin && (
            <div>
              <label htmlFor="report-mine" className="gov-label">
                Mine Scope
              </label>
              <select
                id="report-mine"
                value={mineFilter}
                onChange={(e) => setMineFilter(e.target.value)}
                className="gov-input"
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

          <div>
            <label htmlFor="report-from" className="gov-label">
              From Date (UTC)
            </label>
            <input
              id="report-from"
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="gov-input"
            />
          </div>

          <div>
            <label htmlFor="report-to" className="gov-label">
              To Date (UTC)
            </label>
            <input
              id="report-to"
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="gov-input"
            />
          </div>

          <div className="flex items-center justify-end">
            <button type="button" onClick={resetFilters} className="gov-btn-secondary text-xs w-full sm:w-auto">
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              Reset Scope
            </button>
          </div>
        </div>
        {dateRangeInvalid && (
          <p className="mt-2 text-xs font-medium text-status-critical">
            From Date cannot be later than To Date.
          </p>
        )}
      </section>

      {isLoading ? (
        <div className="gov-card p-6 text-sm text-slate-600">Loading analytics summary...</div>
      ) : isError || !data ? (
        <div className="gov-card p-6 bg-status-critical-bg text-sm text-status-critical">
          Failed to retrieve analytics: {extractErrorMessage(error)}
        </div>
      ) : (
        <>
          {/* Real vs Demo Data Integrity Banner */}
          <section
            aria-label="Operational vs Demonstration Data Breakdown"
            className={`gov-card p-4 border-l-4 ${
              data.has_demo_data ? 'border-l-industrial-orange bg-amber-50/40' : 'border-l-navy-800'
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-navy-900" aria-hidden="true" />
                <h2 className="text-xs font-bold uppercase tracking-wider text-navy-950">
                  Operational vs Demonstration Data Separation
                </h2>
                {data.has_demo_data && (
                  <span className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                    <Info className="h-3 w-3" aria-hidden="true" />
                    Demo / Simulated Records Present
                  </span>
                )}
              </div>
              {data.has_demo_data && dataScope !== 'operational' && (
                <button
                  type="button"
                  onClick={() => setDataScope('operational')}
                  className="gov-btn-secondary py-1 px-2.5 text-xs"
                >
                  Filter to Operational Only
                </button>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6 text-xs">
              {[
                {
                  label: 'Incidents',
                  op: data.real_vs_demo.incidents.operational,
                  demo: data.real_vs_demo.incidents.demo,
                  demoTag: 'Demo',
                },
                {
                  label: 'Corrective Actions',
                  op: data.real_vs_demo.corrective_actions.operational,
                  demo: data.real_vs_demo.corrective_actions.demo,
                  demoTag: 'Demo',
                },
                {
                  label: 'Compliance',
                  op: data.real_vs_demo.compliance_records.operational,
                  demo: data.real_vs_demo.compliance_records.demo,
                  demoTag: 'Demo',
                },
                {
                  label: 'Inspections',
                  op: data.real_vs_demo.inspections.operational,
                  demo: data.real_vs_demo.inspections.demo,
                  demoTag: 'Demo',
                },
                {
                  label: 'AI Events',
                  op: data.real_vs_demo.ai_events.operational,
                  demo: data.real_vs_demo.ai_events.demo,
                  demoTag: 'Demo',
                },
                {
                  label: 'Env. Telemetry',
                  op: data.real_vs_demo.environmental_readings.operational,
                  demo: data.real_vs_demo.environmental_readings.simulated,
                  demoTag: 'Simulated',
                },
              ].map((item) => (
                <div key={item.label} className="rounded border border-surface-border bg-white p-2.5">
                  <div className="text-[11px] font-semibold text-slate-600">{item.label}</div>
                  <div className="mt-1 flex items-baseline justify-between gap-1 tabular-nums">
                    <span className="text-sm font-bold text-navy-950">{item.op}</span>
                    <span className="text-[10px] text-slate-500">Real</span>
                  </div>
                  <div className="flex items-baseline justify-between gap-1 tabular-nums">
                    <span className="text-xs font-semibold text-industrial-orange">{item.demo}</span>
                    <span className="text-[10px] text-slate-500">{item.demoTag}</span>
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Filtered KPI Totals */}
          <section aria-label="Filtered Analytics Totals" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              label="Incidents in Scope"
              value={data.totals.incidents}
              subtext={`${data.totals.open_incidents} open / active`}
              icon={AlertTriangle}
              tone={data.totals.open_incidents > 0 ? 'warning' : 'compliant'}
            />
            <KpiCard
              label="Corrective Actions"
              value={data.totals.corrective_actions}
              subtext={`${data.totals.overdue_actions} overdue requiring attention`}
              icon={ListChecks}
              tone={data.totals.overdue_actions > 0 ? 'critical' : 'default'}
            />
            <KpiCard
              label="Compliance Rate"
              value={`${data.totals.compliance_rate_pct}%`}
              subtext={`${data.totals.compliance_records} statutory records evaluated`}
              icon={FileCheck2}
              tone={data.totals.compliance_rate_pct >= 80 ? 'compliant' : 'warning'}
            />
            <KpiCard
              label="Inspections & AI Reviews"
              value={data.totals.inspections}
              subtext={`${data.totals.ai_events} AI events • ${data.totals.environmental_readings} readings`}
              icon={ClipboardCheck}
            />
          </section>

          {/* Primary 2x2 Charts */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {renderChartCard(
              'Incidents by Category',
              'Distribution across coal-mine safety incident categories',
              data.incidents_by_category,
              '#0F223D'
            )}
            {renderChartCard(
              'Incidents by Severity',
              'Risk classification across low, medium, high, and critical incidents',
              data.incidents_by_severity,
              '#B91C1C'
            )}
            {renderChartCard(
              'Corrective Actions by Status',
              'Remediation execution and independent verification pipeline',
              data.corrective_actions_by_status,
              '#C25E00'
            )}
            {renderChartCard(
              'Statutory Compliance by Status',
              'DGMS / MoEFCC / CPCB compliance posture across assigned records',
              data.compliance_by_status,
              '#1D4ED8'
            )}
          </div>

          {/* Secondary Breakdown Cards: Inspections & Environmental Alerts */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <section className="gov-card p-4">
              <h2 className="text-sm font-bold text-navy-950 border-b border-surface-border pb-2 mb-3">
                Safety Inspections Breakdown
              </h2>
              {data.inspections_by_status.length === 0 ? (
                <p className="py-4 text-xs text-slate-500">No inspection records in selected scope.</p>
              ) : (
                <div className="divide-y divide-surface-border">
                  {data.inspections_by_status.map((row) => (
                    <div key={row.name} className="flex items-center justify-between py-2 text-xs">
                      <StatusBadge value={row.name} />
                      <span className="font-bold text-navy-950 tabular-nums">{row.count}</span>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="gov-card p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2 mb-3">
                <h2 className="text-sm font-bold text-navy-950">Environmental Alert Distribution</h2>
                {data.real_vs_demo.environmental_readings.simulated > 0 && dataScope !== 'operational' && (
                  <SimulatedBadge />
                )}
              </div>
              {data.environmental_alerts_breakdown.length === 0 ? (
                <p className="py-4 text-xs text-slate-500">No environmental telemetry readings in selected scope.</p>
              ) : (
                <div className="divide-y divide-surface-border">
                  {data.environmental_alerts_breakdown.map((row) => (
                    <div key={row.name} className="flex items-center justify-between py-2 text-xs">
                      <StatusBadge value={row.name} />
                      <span className="font-bold text-navy-950 tabular-nums">{row.count} readings</span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
