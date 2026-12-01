import { Fragment, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  FileSearch,
  Lock,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { KpiCard } from '@/components/ui/KpiCard';
import { PageHeader } from '@/components/ui/PageHeader';
import type { Mine } from '@/types';

interface AuditLogEntry {
  id: string;
  user_id: string | null;
  actor_name: string;
  actor_email: string | null;
  actor_mine_id: string | null;
  actor_mine_name: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  previous_state: Record<string, unknown> | null;
  new_state: Record<string, unknown> | null;
  metadata: Record<string, unknown> | null;
  ip_address: string | null;
  created_at: string;
}

interface AuditLogsResponse {
  items: AuditLogEntry[];
  total: number;
  page: number;
  page_size: number;
  available_entity_types: string[];
}

const KNOWN_ENTITY_TYPES = [
  'user',
  'mine',
  'department',
  'mine_location',
  'worker',
  'incident',
  'ai_detection_event',
  'corrective_action',
  'compliance_requirement',
  'compliance_record',
  'inspection',
  'environmental_sensor',
  'environmental_reading',
  'alert_threshold',
  'system_setting',
];

function formatEntityLabel(value: string): string {
  return value.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatJson(value: Record<string, unknown> | null): string {
  if (!value || Object.keys(value).length === 0) return '';
  return JSON.stringify(value, null, 2);
}

export function AuditPage() {
  const { user } = useAuth();
  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;

  const [search, setSearch] = useState('');
  const [entityType, setEntityType] = useState('');
  const [actionFilter, setActionFilter] = useState('');
  const [mineFilter, setMineFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [page, setPage] = useState(1);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const pageSize = 25;

  const dateRangeInvalid = Boolean(dateFrom && dateTo && dateFrom > dateTo);

  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
    enabled: isSuperAdmin,
  });

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['audit-logs', search, entityType, actionFilter, mineFilter, dateFrom, dateTo, page],
    queryFn: async () => {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
      });
      if (search.trim()) params.set('search', search.trim());
      if (entityType) params.set('entity_type', entityType);
      if (actionFilter.trim()) params.set('action', actionFilter.trim());
      if (isSuperAdmin && mineFilter) params.set('mine_id', mineFilter);
      if (dateFrom) params.set('date_from', dateFrom);
      if (dateTo) params.set('date_to', dateTo);
      return (await api.get<AuditLogsResponse>(`/audit/logs?${params}`)).data;
    },
    enabled: !dateRangeInvalid,
  });

  const entityOptions = useMemo(() => {
    const merged = new Set<string>(KNOWN_ENTITY_TYPES);
    (data?.available_entity_types || []).forEach((t) => merged.add(t));
    return Array.from(merged).sort();
  }, [data?.available_entity_types]);

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const rangeStart = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const rangeEnd = Math.min(total, page * pageSize);

  const activeScopeLabel = useMemo(() => {
    if (!isSuperAdmin) return user?.mine_name || 'Assigned Mine Scope';
    if (!mineFilter) return 'All Configured Mines';
    const m = mines.find((item) => item.id === mineFilter);
    return m ? `${m.name} (${m.code})` : 'Filtered Mine';
  }, [isSuperAdmin, user?.mine_name, mineFilter, mines]);

  const resetFilters = () => {
    setSearch('');
    setEntityType('');
    setActionFilter('');
    setMineFilter('');
    setDateFrom('');
    setDateTo('');
    setPage(1);
    setExpandedId(null);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Immutable Audit Trail"
        description="Chronological governance ledger capturing authentication, RBAC changes, configuration updates, safety escalations, compliance reviews, and corrective action verification."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded border border-navy-200 bg-navy-50 px-2.5 py-1.5 text-xs font-semibold text-navy-900">
              <Lock className="h-3.5 w-3.5" aria-hidden="true" />
              Read-Only Ledger
            </span>
            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching || dateRangeInvalid}
              className="gov-btn-secondary text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
              Refresh
            </button>
          </div>
        }
      />

      {/* Audit KPI Strip */}
      <section aria-label="Audit Trail Summary" className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiCard
          label="Matching Audit Events"
          value={total}
          subtext={total > 0 ? `Showing ${rangeStart}-${rangeEnd} of ${total}` : 'No records matching active filters'}
          icon={FileSearch}
        />
        <KpiCard
          label="Authorized Scope"
          value={isSuperAdmin ? 'Platform' : 'Mine-Scoped'}
          subtext={activeScopeLabel}
          icon={ShieldCheck}
          tone="compliant"
        />
        <KpiCard
          label="Tamper Protection"
          value="Append-Only"
          subtext="Update and delete routes are permanently disabled"
          icon={Lock}
        />
      </section>

      {/* Filter Toolbar */}
      <section className="gov-card p-4 space-y-3" aria-label="Audit Trail Filters">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-6">
          <div className="lg:col-span-2">
            <label htmlFor="audit-search" className="gov-label">
              Search Actor, Action, Entity ID or IP
            </label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="audit-search"
                type="text"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
                placeholder="e.g. Officer, incident_created, 10.0.0.1"
                className="gov-input pl-8"
              />
            </div>
          </div>

          <div>
            <label htmlFor="audit-entity" className="gov-label">
              Entity Type
            </label>
            <select
              id="audit-entity"
              value={entityType}
              onChange={(e) => {
                setEntityType(e.target.value);
                setPage(1);
              }}
              className="gov-input"
            >
              <option value="">All Entities</option>
              {entityOptions.map((et) => (
                <option key={et} value={et}>
                  {formatEntityLabel(et)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="audit-action" className="gov-label">
              Action Keyword
            </label>
            <input
              id="audit-action"
              type="text"
              value={actionFilter}
              onChange={(e) => {
                setActionFilter(e.target.value);
                setPage(1);
              }}
              placeholder="e.g. login, verify, update"
              className="gov-input"
            />
          </div>

          <div>
            <label htmlFor="audit-from" className="gov-label">
              From Date (UTC)
            </label>
            <input
              id="audit-from"
              type="date"
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setPage(1);
              }}
              className="gov-input"
            />
          </div>

          <div>
            <label htmlFor="audit-to" className="gov-label">
              To Date (UTC)
            </label>
            <input
              id="audit-to"
              type="date"
              value={dateTo}
              onChange={(e) => {
                setDateTo(e.target.value);
                setPage(1);
              }}
              className="gov-input"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-surface-border pt-3">
          <div className="flex flex-wrap items-center gap-3">
            {isSuperAdmin && (
              <div className="flex items-center gap-2">
                <label htmlFor="audit-mine" className="text-xs font-semibold text-slate-700">
                  Actor Mine:
                </label>
                <select
                  id="audit-mine"
                  value={mineFilter}
                  onChange={(e) => {
                    setMineFilter(e.target.value);
                    setPage(1);
                  }}
                  className="gov-input py-1 text-xs w-56"
                >
                  <option value="">All Mines & Platform Admins</option>
                  {mines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} ({m.code})
                    </option>
                  ))}
                </select>
              </div>
            )}
            {dateRangeInvalid && (
              <span className="text-xs font-medium text-status-critical">
                From Date cannot be after To Date.
              </span>
            )}
          </div>
          <button type="button" onClick={resetFilters} className="gov-btn-secondary text-xs">
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            Reset Filters
          </button>
        </div>
      </section>

      {/* Audit Ledger Table */}
      <section className="gov-card overflow-hidden">
        {isLoading ? (
          <div className="p-6 text-sm text-slate-600">Loading immutable audit records...</div>
        ) : isError ? (
          <div className="p-6 text-sm text-status-critical bg-status-critical-bg">
            Failed to load audit records: {extractErrorMessage(error)}
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-navy-50 text-slate-700 uppercase border-b border-surface-border">
                  <tr>
                    <th className="px-3 py-2.5 font-semibold">Timestamp</th>
                    <th className="px-3 py-2.5 font-semibold">Actor</th>
                    <th className="px-3 py-2.5 font-semibold">Action</th>
                    <th className="px-3 py-2.5 font-semibold">Entity</th>
                    <th className="px-3 py-2.5 font-semibold">Entity ID</th>
                    <th className="px-3 py-2.5 font-semibold">Source IP</th>
                    <th className="px-3 py-2.5 font-semibold text-right">State Diff</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-border">
                  {!data || data.items.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                        No audit events recorded matching your active criteria.
                      </td>
                    </tr>
                  ) : (
                    data.items.map((entry) => {
                      const isExpanded = expandedId === entry.id;
                      const prevStr = formatJson(entry.previous_state);
                      const nextStr = formatJson(entry.new_state);
                      const metaStr = formatJson(entry.metadata);
                      const hasDetails = Boolean(prevStr || nextStr || metaStr);

                      return (
                        <Fragment key={entry.id}>
                          <tr className={`hover:bg-slate-50 ${isExpanded ? 'bg-navy-50/40' : ''}`}>
                            <td className="px-3 py-2.5 whitespace-nowrap text-slate-700 tabular-nums">
                              <div className="font-medium text-slate-900">
                                {new Date(entry.created_at).toLocaleString()}
                              </div>
                              <div className="text-[10px] text-slate-500">
                                {entry.created_at.slice(0, 19).replace('T', ' ')} UTC
                              </div>
                            </td>
                            <td className="px-3 py-2.5">
                              <div className="font-semibold text-slate-900">{entry.actor_name}</div>
                              <div className="text-[11px] text-slate-500">
                                {entry.actor_email || 'System process'}
                                {entry.actor_mine_name ? ` • ${entry.actor_mine_name}` : ''}
                              </div>
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="inline-flex rounded border border-navy-200 bg-navy-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-navy-900">
                                {entry.action}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-slate-800 font-medium">
                              {formatEntityLabel(entry.entity_type)}
                            </td>
                            <td className="px-3 py-2.5 font-mono text-[11px] text-slate-600 max-w-[180px] truncate" title={entry.entity_id || ''}>
                              {entry.entity_id || '—'}
                            </td>
                            <td className="px-3 py-2.5 font-mono text-[11px] text-slate-600 whitespace-nowrap">
                              {entry.ip_address || '—'}
                            </td>
                            <td className="px-3 py-2.5 text-right whitespace-nowrap">
                              <button
                                type="button"
                                onClick={() => setExpandedId(isExpanded ? null : entry.id)}
                                className="inline-flex items-center gap-1 rounded border border-surface-border bg-white px-2 py-1 text-[11px] font-semibold text-navy-900 hover:bg-navy-50"
                                aria-expanded={isExpanded}
                              >
                                {hasDetails ? 'Inspect' : 'Details'}
                                {isExpanded ? (
                                  <ChevronUp className="h-3 w-3" aria-hidden="true" />
                                ) : (
                                  <ChevronDown className="h-3 w-3" aria-hidden="true" />
                                )}
                              </button>
                            </td>
                          </tr>
                          {isExpanded && (
                            <tr className="bg-surface-muted/60">
                              <td colSpan={7} className="px-4 py-3">
                                <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                                  <div className="rounded border border-surface-border bg-white p-3">
                                    <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-600 mb-1.5">
                                      Previous State
                                    </h3>
                                    {prevStr ? (
                                      <pre className="max-h-48 overflow-auto rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-800">
                                        {prevStr}
                                      </pre>
                                    ) : (
                                      <p className="text-xs text-slate-500">No prior state captured.</p>
                                    )}
                                  </div>

                                  <div className="rounded border border-surface-border bg-white p-3">
                                    <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-600 mb-1.5">
                                      New State
                                    </h3>
                                    {nextStr ? (
                                      <pre className="max-h-48 overflow-auto rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-800">
                                        {nextStr}
                                      </pre>
                                    ) : (
                                      <p className="text-xs text-slate-500">No new state captured.</p>
                                    )}
                                  </div>

                                  <div className="rounded border border-surface-border bg-white p-3">
                                    <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-600 mb-1.5">
                                      Event Metadata
                                    </h3>
                                    <div className="space-y-1 text-[11px] text-slate-600 mb-2">
                                      <div>
                                        <span className="font-semibold text-slate-800">Audit ID:</span>{' '}
                                        <span className="font-mono">{entry.id}</span>
                                      </div>
                                      <div>
                                        <span className="font-semibold text-slate-800">Actor ID:</span>{' '}
                                        <span className="font-mono">{entry.user_id || 'system'}</span>
                                      </div>
                                    </div>
                                    {metaStr ? (
                                      <pre className="max-h-36 overflow-auto rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-800">
                                        {metaStr}
                                      </pre>
                                    ) : (
                                      <p className="text-xs text-slate-500">No additional metadata.</p>
                                    )}
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {/* Pagination Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-surface-border bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
              <span>
                Showing <strong className="text-slate-900">{rangeStart}</strong>–
                <strong className="text-slate-900">{rangeEnd}</strong> of{' '}
                <strong className="text-slate-900">{total}</strong> audit entries
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => {
                    setPage((p) => Math.max(1, p - 1));
                    setExpandedId(null);
                  }}
                  className="gov-btn-secondary py-1 px-2.5 text-xs disabled:opacity-50"
                >
                  <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" /> Previous
                </button>
                <span className="font-medium text-slate-800 tabular-nums">
                  Page {page} of {totalPages}
                </span>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => {
                    setPage((p) => Math.min(totalPages, p + 1));
                    setExpandedId(null);
                  }}
                  className="gov-btn-secondary py-1 px-2.5 text-xs disabled:opacity-50"
                >
                  Next <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
