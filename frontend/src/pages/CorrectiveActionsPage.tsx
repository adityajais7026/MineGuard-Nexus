import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Download,
  Plus,
  Search,
  ShieldAlert,
  Upload,
  X,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import type { CorrectiveAction, Department, Mine } from '@/types';

const SOURCE_TYPE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'incident', label: 'Safety Incident' },
  { value: 'compliance', label: 'Statutory Compliance' },
  { value: 'inspection', label: 'Mine Inspection' },
  { value: 'environmental', label: 'Environmental Alert' },
  { value: 'ai_detection', label: 'AI Detection' },
];

interface AssignableUser {
  id: string;
  full_name: string;
  roles: string[];
}

export function CorrectiveActionsPage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const canCreate = hasPermission('corrective_actions:create');
  const canSubmit = hasPermission('corrective_actions:submit_evidence');
  const canVerify = hasPermission('corrective_actions:verify');
  const canConfigureMines = hasPermission('admin:mines');

  // Filter & pagination state
  const [search, setSearch] = useState('');
  const [mineFilter, setMineFilter] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [priorityFilter, setPriorityFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [page, setPage] = useState(1);
  const pageSize = 15;

  // Panels & feedback
  const [showCreate, setShowCreate] = useState(false);
  const [selected, setSelected] = useState<CorrectiveAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create form state
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [sourceType, setSourceType] = useState('incident');
  const [mineId, setMineId] = useState(user?.mine_id || '');
  const [departmentId, setDepartmentId] = useState('');
  const [assignedTo, setAssignedTo] = useState('');
  const [priority, setPriority] = useState('high');
  const [dueDate, setDueDate] = useState('');

  // Progress & verification state
  const [progressNotes, setProgressNotes] = useState('');
  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const [verifyNotes, setVerifyNotes] = useState('');

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Queries
  const { data, isLoading, isError, error: queryError } = useQuery({
    queryKey: [
      'corrective-actions',
      search,
      mineFilter,
      sourceFilter,
      priorityFilter,
      statusFilter,
      overdueOnly,
      page,
    ],
    queryFn: async () => {
      const qs = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (search.trim()) qs.set('search', search.trim());
      if (mineFilter) qs.set('mine_id', mineFilter);
      if (sourceFilter) qs.set('source_type', sourceFilter);
      if (priorityFilter) qs.set('priority', priorityFilter);
      if (statusFilter) qs.set('status', statusFilter);
      if (overdueOnly) qs.set('overdue_only', 'true');
      return (
        await api.get<{ items: CorrectiveAction[]; total: number; page: number; page_size: number }>(
          `/corrective-actions?${qs}`
        )
      ).data;
    },
  });

  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
  });

  const { data: departments = [] } = useQuery({
    queryKey: ['admin-departments'],
    queryFn: async () => (await api.get<Department[]>('/admin/departments')).data,
  });

  const { data: assignable = [] } = useQuery({
    queryKey: ['assignable-users'],
    enabled: canCreate,
    queryFn: async () => (await api.get<AssignableUser[]>('/admin/assignable-users')).data,
  });

  const actions = useMemo(() => data?.items ?? [], [data?.items]);
  const totalCount = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const resolvedCreateMine = mineId || mines[0]?.id || '';
  const createDepts = useMemo(
    () => departments.filter((d) => d.mine_id === resolvedCreateMine && d.is_active),
    [departments, resolvedCreateMine]
  );

  const metrics = useMemo(() => {
    let open = 0;
    let awaitingVerify = 0;
    let overdue = 0;
    for (const ca of actions) {
      if (ca.status !== 'closed' && ca.status !== 'verified') open += 1;
      if (ca.status === 'evidence_submitted') awaitingVerify += 1;
      if (ca.is_overdue) overdue += 1;
    }
    return { total: totalCount, open, awaitingVerify, overdue };
  }, [actions, totalCount]);

  // Separation of duties check in UI (mirrors backend strict enforcement)
  const selfVerificationBlockedReason = useMemo(() => {
    if (!selected || !user) return null;
    if (selected.assigned_to === user.id) {
      return 'Separation of Duties: You are the assigned executor for this action. Another authorized officer must independently verify and close it.';
    }
    if (selected.evidence_items.some((ev) => ev.submitted_by === user.id)) {
      return 'Separation of Duties: You submitted evidence on this action. Another authorized officer must independently verify and close it.';
    }
    return null;
  }, [selected, user]);

  const handleDownloadEvidence = async (attachmentId: string, filename: string) => {
    try {
      const res = await api.get(`/files/${attachmentId}/download`, { responseType: 'blob' });
      const blobUrl = window.URL.createObjectURL(res.data);
      const link = document.createElement('a');
      link.href = blobUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(blobUrl);
    } catch (err) {
      setError(extractErrorMessage(err));
    }
  };

  // Mutations
  const createMut = useMutation({
    mutationFn: async () => {
      if (!resolvedCreateMine) throw new Error('Configure and select a mine site first.');
      return (
        await api.post<CorrectiveAction>('/corrective-actions', {
          title: title.trim(),
          description: description.trim(),
          source_type: sourceType,
          mine_id: resolvedCreateMine,
          department_id: departmentId || null,
          assigned_to: assignedTo,
          priority,
          due_date: new Date(dueDate).toISOString(),
        })
      ).data;
    },
    onSuccess: (created) => {
      setShowCreate(false);
      setTitle('');
      setDescription('');
      setDepartmentId('');
      setAssignedTo('');
      setSelected(created);
      flashSuccess(`Corrective Action ${created.action_code} assigned.`);
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const submitProgressMut = useMutation({
    mutationFn: async ({
      id,
      status,
    }: {
      id: string;
      status: 'in_progress' | 'evidence_submitted';
    }) => {
      let attachment_id: string | undefined;
      if (evidenceFile) {
        const fd = new FormData();
        fd.append('file', evidenceFile);
        fd.append('entity_type', 'corrective_action');
        fd.append('entity_id', id);
        const up = await api.post<{ id: string }>('/files/upload', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        });
        attachment_id = up.data.id;
      }
      return (
        await api.post<CorrectiveAction>(`/corrective-actions/${id}/progress`, {
          status,
          notes: progressNotes.trim(),
          attachment_id,
        })
      ).data;
    },
    onSuccess: (updated) => {
      setSelected(updated);
      setProgressNotes('');
      setEvidenceFile(null);
      flashSuccess(
        updated.status === 'evidence_submitted'
          ? `Completion evidence submitted on ${updated.action_code} for independent officer verification.`
          : `Progress logged on ${updated.action_code}.`
      );
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const verifyMut = useMutation({
    mutationFn: async ({ id, approved }: { id: string; approved: boolean }) =>
      (
        await api.post<CorrectiveAction>(`/corrective-actions/${id}/verify`, {
          approved,
          verification_notes: verifyNotes.trim() || undefined,
        })
      ).data,
    onSuccess: (updated) => {
      setSelected(updated);
      setVerifyNotes('');
      flashSuccess(
        updated.status === 'closed'
          ? `Corrective Action ${updated.action_code} verified and closed.`
          : `Corrective Action ${updated.action_code} returned for rework.`
      );
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const escalateMut = useMutation({
    mutationFn: async () =>
      (
        await api.post<{ escalated_count: number; action_codes: string[] }>(
          '/corrective-actions/escalate-overdue'
        )
      ).data,
    onSuccess: (res) => {
      if (res.escalated_count > 0) {
        flashSuccess(
          `Escalated ${res.escalated_count} overdue action(s): ${res.action_codes.join(', ')}.`
        );
      } else {
        flashSuccess('No unescalated overdue corrective actions found in scope.');
      }
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const hasFilters = Boolean(
    search.trim() || mineFilter || sourceFilter || priorityFilter || statusFilter || overdueOnly
  );

  const clearFilters = () => {
    setSearch('');
    setMineFilter('');
    setSourceFilter('');
    setPriorityFilter('');
    setStatusFilter('');
    setOverdueOnly(false);
    setPage(1);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title={user?.roles.length === 1 && user.roles[0] === 'worker' ? 'My Assigned Safety Tasks' : 'Corrective Action Management'}
        description={
          user?.roles.length === 1 && user.roles[0] === 'worker'
            ? 'View corrective action tasks assigned specifically to you, update work progress, and submit completion evidence for officer verification.'
            : 'Track assigned hazard remediations, evidence submissions, independent officer verification (separation of duties), and overdue escalations.'
        }
        actions={
          <div className="flex flex-wrap gap-2">
            {canVerify && (
              <button
                type="button"
                onClick={() => escalateMut.mutate()}
                disabled={escalateMut.isPending}
                className="gov-btn-secondary text-xs"
              >
                <AlertTriangle className="h-3.5 w-3.5 text-industrial-orange" aria-hidden="true" />
                {escalateMut.isPending ? 'Escalating...' : 'Escalate Overdue Tasks'}
              </button>
            )}
            {canCreate && (
              <button
                type="button"
                onClick={() => setShowCreate((v) => !v)}
                className="gov-btn-accent text-xs"
              >
                {showCreate ? <X className="h-3.5 w-3.5" aria-hidden="true" /> : <Plus className="h-3.5 w-3.5" aria-hidden="true" />}
                {showCreate ? 'Close Form' : 'Assign Corrective Action'}
              </button>
            )}
          </div>
        }
      />

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div className="flex-1">{error}</div>
          <button type="button" onClick={() => setError(null)} className="hover:underline">
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="flex items-start gap-2 rounded border border-emerald-300 bg-status-compliant-bg p-3 text-xs text-status-compliant"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div className="flex-1">{notice}</div>
          <button type="button" onClick={() => setNotice(null)} className="hover:underline">
            Dismiss
          </button>
        </div>
      )}

      {canCreate && mines.length === 0 && (
        <div className="flex items-center justify-between gap-3 rounded border border-amber-300 bg-status-warning-bg p-3.5 text-xs text-status-warning">
          <span>
            No mine sites are configured yet. Configure at least one mine before assigning
            corrective actions.
          </span>
          {canConfigureMines && (
            <Link to="/admin" className="gov-btn-secondary shrink-0 text-xs">
              Open Administration
            </Link>
          )}
        </div>
      )}

      {/* KPI Strip */}
      <section aria-label="Corrective action summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Matching Actions
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-950">{metrics.total}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Open (Current Page)
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-900">{metrics.open}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Awaiting Verification
          </div>
          <div className="mt-1 text-2xl font-bold text-status-info">{metrics.awaitingVerify}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Overdue Tasks
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.overdue > 0 ? 'text-status-critical' : 'text-status-compliant'
            }`}
          >
            {metrics.overdue}
          </div>
        </div>
      </section>

      {/* Create Action Form */}
      {showCreate && canCreate && (
        <section className="gov-card border-l-4 border-l-navy-900 p-5">
          <h2 className="text-sm font-bold text-navy-950">Create & Assign Corrective Action</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="ca-title" className="gov-label">Action Title *</label>
              <input
                id="ca-title"
                required
                minLength={4}
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="ca-src" className="gov-label">Source Type</label>
              <select
                id="ca-src"
                value={sourceType}
                onChange={(e) => setSourceType(e.target.value)}
                className="gov-input"
              >
                {SOURCE_TYPE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ca-mine" className="gov-label">Mine Site *</label>
              <select
                id="ca-mine"
                required
                value={resolvedCreateMine}
                onChange={(e) => {
                  setMineId(e.target.value);
                  setDepartmentId('');
                }}
                disabled={mines.length === 0}
                className="gov-input"
              >
                {mines.map((m) => (
                  <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ca-dept" className="gov-label">Department</label>
              <select
                id="ca-dept"
                value={departmentId}
                onChange={(e) => setDepartmentId(e.target.value)}
                className="gov-input"
              >
                <option value="">— Mine-Wide —</option>
                {createDepts.map((d) => (
                  <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ca-assignee" className="gov-label">Responsible Person *</label>
              <select
                id="ca-assignee"
                required
                value={assignedTo}
                onChange={(e) => setAssignedTo(e.target.value)}
                className="gov-input"
              >
                <option value="">Select assignee...</option>
                {assignable.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name} ({u.roles.join(', ')})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ca-pri" className="gov-label">Priority</label>
              <select
                id="ca-pri"
                value={priority}
                onChange={(e) => setPriority(e.target.value)}
                className="gov-input"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="urgent">Urgent</option>
              </select>
            </div>
            <div>
              <label htmlFor="ca-due" className="gov-label">Deadline *</label>
              <input
                id="ca-due"
                type="datetime-local"
                required
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="ca-desc" className="gov-label">
                Instructions & Verification Criteria *
              </label>
              <textarea
                id="ca-desc"
                required
                minLength={5}
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2 lg:col-span-3">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="gov-btn-secondary"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={createMut.isPending || mines.length === 0}
                className="gov-btn-primary"
              >
                {createMut.isPending ? 'Creating...' : 'Create Action'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Filter Bar */}
      <section aria-label="Filter corrective actions" className="gov-card p-3.5">
        <div className="grid grid-cols-1 items-center gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
            <input
              type="text"
              aria-label="Search corrective actions"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search code, title, or instructions..."
              className="gov-input pl-9"
            />
          </div>

          {(isSuperAdmin || mines.length > 1) && (
            <select
              aria-label="Filter by mine"
              value={mineFilter}
              onChange={(e) => {
                setMineFilter(e.target.value);
                setPage(1);
              }}
              className="gov-input"
            >
              <option value="">All Mines</option>
              {mines.map((m) => (
                <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
              ))}
            </select>
          )}

          <select
            aria-label="Filter by source"
            value={sourceFilter}
            onChange={(e) => {
              setSourceFilter(e.target.value);
              setPage(1);
            }}
            className="gov-input"
          >
            <option value="">All Sources</option>
            {SOURCE_TYPE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(1);
            }}
            className="gov-input"
          >
            <option value="">All Statuses</option>
            <option value="assigned">Assigned</option>
            <option value="in_progress">In Progress</option>
            <option value="evidence_submitted">Evidence Submitted</option>
            <option value="closed">Verified & Closed</option>
          </select>

          <div className="flex items-center justify-between gap-2">
            <select
              aria-label="Filter by priority"
              value={priorityFilter}
              onChange={(e) => {
                setPriorityFilter(e.target.value);
                setPage(1);
              }}
              className="gov-input"
            >
              <option value="">All Priorities</option>
              <option value="urgent">Urgent</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </div>
        </div>
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-surface-border pt-2.5 text-xs">
          <label className="flex items-center gap-1.5 text-slate-700">
            <input
              type="checkbox"
              checked={overdueOnly}
              onChange={(e) => {
                setOverdueOnly(e.target.checked);
                setPage(1);
              }}
            />
            Show overdue corrective actions only
          </label>
          {hasFilters && (
            <button type="button" onClick={clearFilters} className="gov-btn-secondary px-2.5 py-1 text-xs">
              Reset Filters
            </button>
          )}
        </div>
      </section>

      {/* Actions Table */}
      <section className="gov-card overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-navy-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5">Code</th>
              <th className="px-3.5 py-2.5">Action Title & Source</th>
              <th className="px-3.5 py-2.5">Assigned To</th>
              <th className="px-3.5 py-2.5">Priority</th>
              <th className="px-3.5 py-2.5">Status</th>
              <th className="px-3.5 py-2.5">Deadline</th>
              <th className="px-3.5 py-2.5 text-right">Manage</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {isLoading ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading corrective actions...
                </td>
              </tr>
            ) : isError ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-status-critical">
                  Failed to load corrective actions: {extractErrorMessage(queryError)}
                </td>
              </tr>
            ) : !actions.length ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  {hasFilters
                    ? 'No corrective actions match your filter criteria.'
                    : 'No corrective actions assigned in scope yet.'}
                </td>
              </tr>
            ) : (
              actions.map((ca) => (
                <tr
                  key={ca.id}
                  className={selected?.id === ca.id ? 'bg-navy-50/60' : 'hover:bg-slate-50'}
                >
                  <td className="px-3.5 py-2.5 align-top whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-navy-900">
                        {ca.action_code}
                      </span>
                      {ca.is_demo && (
                        <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                          DEMO
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="font-medium text-slate-900">{ca.title}</div>
                    <div className="text-[11px] text-slate-500 capitalize">
                      {ca.mine_name} · Source: {ca.source_type.replace(/_/g, ' ')}
                      {ca.incident_number ? ` (${ca.incident_number})` : ''}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">{ca.assignee_name}</td>
                  <td className="px-3.5 py-2.5 align-top">
                    <StatusBadge value={ca.priority} />
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="flex flex-wrap gap-1">
                      <StatusBadge value={ca.status} />
                      {ca.is_overdue && <StatusBadge value="critical" />}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-slate-600">
                    <div className={ca.is_overdue ? 'font-semibold text-status-critical' : ''}>
                      {new Date(ca.due_date).toLocaleDateString('en-IN')}
                    </div>
                    {ca.escalated_at && (
                      <div className="text-[10px] font-semibold uppercase text-industrial-orange">
                        Escalated
                      </div>
                    )}
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-right">
                    <button
                      type="button"
                      onClick={() => {
                        setError(null);
                        setSelected(ca);
                      }}
                      className="gov-btn-secondary px-2.5 py-1 text-xs"
                    >
                      Open
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>

        {totalCount > pageSize && (
          <div className="flex items-center justify-between border-t border-surface-border px-4 py-2.5 text-xs text-slate-600">
            <span>
              Page {page} of {totalPages} ({totalCount} total actions)
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="gov-btn-secondary px-2.5 py-1 text-xs"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="gov-btn-secondary px-2.5 py-1 text-xs"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </section>

      {/* Selected Action Detail, Evidence Log & Separation-of-Duties Verification */}
      {selected && (
        <section className="gov-card border-t-4 border-t-navy-900 p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-surface-border pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-bold text-navy-900">
                  {selected.action_code}
                </span>
                <StatusBadge value={selected.priority} />
                <StatusBadge value={selected.status} />
                {selected.is_overdue && <StatusBadge value="critical" />}
              </div>
              <h2 className="mt-1 text-base font-bold text-slate-900">{selected.title}</h2>
              <p className="text-xs text-slate-600">
                {selected.mine_name}
                {selected.department_name ? ` · ${selected.department_name}` : ''} • Assigned to{' '}
                <strong>{selected.assignee_name}</strong> by {selected.creator_name || 'Officer'} •
                Due {new Date(selected.due_date).toLocaleString('en-IN')}
                {selected.incident_number ? ` • Incident: ${selected.incident_number}` : ''}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setSelected(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>

          <p className="whitespace-pre-wrap text-sm text-slate-700">{selected.description}</p>

          {selected.verification_notes && (
            <div
              className={`rounded border p-3 text-xs ${
                selected.status === 'closed'
                  ? 'border-emerald-200 bg-status-compliant-bg text-slate-800'
                  : 'border-amber-200 bg-status-warning-bg text-slate-800'
              }`}
            >
              <strong>
                {selected.status === 'closed'
                  ? `Verified & Closed by ${selected.verifier_name || 'Officer'}: `
                  : 'Verification / Return Notes: '}
              </strong>
              {selected.verification_notes}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {canSubmit && selected.status !== 'closed' && (
              <div className="space-y-2.5 rounded border border-surface-border bg-surface-muted p-3.5">
                <h3 className="text-xs font-bold uppercase text-navy-950">
                  Update Progress & Submit Evidence
                </h3>
                <textarea
                  rows={2}
                  value={progressNotes}
                  onChange={(e) => setProgressNotes(e.target.value)}
                  placeholder="Describe remediation steps completed..."
                  className="gov-input"
                />
                <input
                  type="file"
                  accept="image/*,application/pdf,.csv,.txt"
                  onChange={(e) => setEvidenceFile(e.target.files?.[0] || null)}
                  className="gov-input py-1.5 text-xs"
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={!progressNotes.trim() || submitProgressMut.isPending}
                    onClick={() =>
                      submitProgressMut.mutate({ id: selected.id, status: 'in_progress' })
                    }
                    className="gov-btn-secondary text-xs"
                  >
                    Log Progress
                  </button>
                  <button
                    type="button"
                    disabled={!progressNotes.trim() || submitProgressMut.isPending}
                    onClick={() =>
                      submitProgressMut.mutate({ id: selected.id, status: 'evidence_submitted' })
                    }
                    className="gov-btn-primary text-xs"
                  >
                    <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                    Submit Completion Evidence
                  </button>
                </div>
              </div>
            )}

            {canVerify && selected.status !== 'closed' && (
              <div className="space-y-2.5 rounded border border-surface-border bg-surface-muted p-3.5">
                <h3 className="text-xs font-bold uppercase text-navy-950">
                  Independent Officer Verification & Closure
                </h3>
                {selfVerificationBlockedReason ? (
                  <div className="flex items-start gap-2 rounded border border-amber-300 bg-status-warning-bg p-2.5 text-xs text-status-warning">
                    <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{selfVerificationBlockedReason}</span>
                  </div>
                ) : (
                  <>
                    <textarea
                      rows={2}
                      value={verifyNotes}
                      onChange={(e) => setVerifyNotes(e.target.value)}
                      placeholder="Independent verification remarks..."
                      className="gov-input"
                    />
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={
                          verifyMut.isPending || selected.status !== 'evidence_submitted'
                        }
                        onClick={() => verifyMut.mutate({ id: selected.id, approved: true })}
                        title={
                          selected.status !== 'evidence_submitted'
                            ? 'Completion evidence must be submitted before approval'
                            : 'Verify and close action'
                        }
                        className="gov-btn-primary text-xs"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                        Verify & Close
                      </button>
                      <button
                        type="button"
                        disabled={
                          verifyMut.isPending ||
                          !['evidence_submitted', 'in_progress'].includes(selected.status)
                        }
                        onClick={() => verifyMut.mutate({ id: selected.id, approved: false })}
                        className="gov-btn-accent text-xs"
                      >
                        Return for Rework
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>

          <div>
            <h3 className="mb-2 text-xs font-bold uppercase text-slate-600">
              Submitted Evidence Log ({selected.evidence_items.length})
            </h3>
            {selected.evidence_items.length === 0 ? (
              <p className="text-xs text-slate-500">No evidence submissions recorded yet.</p>
            ) : (
              <ul className="divide-y divide-surface-border rounded border border-surface-border">
                {selected.evidence_items.map((ev) => (
                  <li
                    key={ev.id}
                    className="flex flex-wrap items-center justify-between gap-2 p-2.5 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <span className="font-semibold text-slate-900">{ev.submitter_name}</span>:{' '}
                      {ev.notes}
                      <div className="text-[11px] text-slate-500">
                        {new Date(ev.submitted_at).toLocaleString('en-IN')}
                      </div>
                    </div>
                    {ev.attachment_id && ev.attachment_filename && (
                      <button
                        type="button"
                        onClick={() =>
                          void handleDownloadEvidence(ev.attachment_id!, ev.attachment_filename!)
                        }
                        className="gov-btn-secondary shrink-0 px-2.5 py-1 text-xs"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        {ev.attachment_filename}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
