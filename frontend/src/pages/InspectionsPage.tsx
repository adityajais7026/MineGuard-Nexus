import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  Download,
  Paperclip,
  Plus,
  Search,
  Upload,
  X,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import type { Department, Mine, MineLocation } from '@/types';

const INSPECTION_CATEGORIES: Array<{ value: string; label: string }> = [
  { value: 'workplace_safety', label: 'Workplace Safety' },
  { value: 'equipment_safety', label: 'Equipment Safety' },
  { value: 'ppe_compliance', label: 'PPE Compliance' },
  { value: 'environmental_inspection', label: 'Environmental Inspection' },
  { value: 'operational_compliance', label: 'Operational Compliance' },
];

interface InspectionChecklist {
  id: string;
  item_text: string;
  sort_order: number;
  status: string;
  remarks?: string | null;
}

interface InspectionFinding {
  id: string;
  title: string;
  description: string;
  severity: string;
  is_violation: boolean;
  photo_attachment_id?: string | null;
  photo_filename?: string | null;
  corrective_action_id?: string | null;
  corrective_action_code?: string | null;
  corrective_action_status?: string | null;
  corrective_action_assignee?: string | null;
}

interface Inspection {
  id: string;
  inspection_code: string;
  title: string;
  category: string;
  mine_id: string;
  mine_name?: string | null;
  department_id?: string | null;
  department_name?: string | null;
  location_id?: string | null;
  location_name?: string | null;
  inspector_id: string;
  inspector_name?: string | null;
  scheduled_at: string;
  completed_at?: string | null;
  status: string;
  overall_result?: string | null;
  summary_notes?: string | null;
  is_demo: boolean;
  checklists: InspectionChecklist[];
  findings: InspectionFinding[];
}

interface AssignableUser {
  id: string;
  full_name: string;
  roles: string[];
}

export function InspectionsPage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const isSupervisorOnly = (user?.roles.length === 1 && user.roles[0] === 'site_supervisor') ?? false;
  const canCreate = hasPermission('inspections:create');
  const canConduct = hasPermission('inspections:conduct');
  const canCreateCA = hasPermission('corrective_actions:create');
  const canConfigureMines = hasPermission('admin:mines');

  // Filter state
  const [search, setSearch] = useState('');
  const [filterMineId, setFilterMineId] = useState('');
  const [filterCategory, setFilterCategory] = useState('');
  const [filterStatus, setFilterStatus] = useState('');

  // Panel / banner state
  const [showCreate, setShowCreate] = useState(false);
  const [selected, setSelected] = useState<Inspection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Schedule inspection form
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('workplace_safety');
  const [mineId, setMineId] = useState(user?.mine_id || '');
  const [departmentId, setDepartmentId] = useState('');
  const [locationId, setLocationId] = useState('');
  const [inspectorId, setInspectorId] = useState(user?.id || '');
  const [scheduledAt, setScheduledAt] = useState('');
  const [customChecklistText, setCustomChecklistText] = useState('');

  // Checklist remarks draft map
  const [remarksByItem, setRemarksByItem] = useState<Record<string, string>>({});

  // Finding & complete form
  const [findingTitle, setFindingTitle] = useState('');
  const [findingDesc, setFindingDesc] = useState('');
  const [findingSeverity, setFindingSeverity] = useState('high');
  const [findingIsViolation, setFindingIsViolation] = useState(true);
  const [findingPhoto, setFindingPhoto] = useState<File | null>(null);
  const [findingCreateCA, setFindingCreateCA] = useState(false);
  const [findingCaAssigneeId, setFindingCaAssigneeId] = useState('');
  const [overallResult, setOverallResult] = useState('satisfactory');
  const [summaryNotes, setSummaryNotes] = useState('');

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Queries
  const { data, isLoading, isError, error: queryError } = useQuery({
    queryKey: ['inspections', search, filterMineId, filterCategory, filterStatus],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (filterMineId) qs.set('mine_id', filterMineId);
      if (filterCategory) qs.set('category', filterCategory);
      if (filterStatus) qs.set('status', filterStatus);
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      return (await api.get<{ items: Inspection[]; total: number }>(`/inspections${suffix}`)).data;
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

  const { data: locations = [] } = useQuery({
    queryKey: ['admin-locations'],
    queryFn: async () => (await api.get<MineLocation[]>('/admin/locations')).data,
  });

  const { data: assignable = [] } = useQuery({
    queryKey: ['assignable-users'],
    enabled: canCreate || canCreateCA,
    queryFn: async () => (await api.get<AssignableUser[]>('/admin/assignable-users')).data,
  });

  const inspections = useMemo(() => data?.items ?? [], [data?.items]);
  const resolvedMineId = mineId || mines[0]?.id || '';
  const createDepts = useMemo(
    () => departments.filter((d) => d.mine_id === resolvedMineId && d.is_active),
    [departments, resolvedMineId]
  );
  const createLocations = useMemo(
    () =>
      locations.filter(
        (l) =>
          l.mine_id === resolvedMineId &&
          l.is_active &&
          (!departmentId || !l.department_id || l.department_id === departmentId)
      ),
    [locations, resolvedMineId, departmentId]
  );

  const metrics = useMemo(() => {
    let scheduled = 0;
    let inProgress = 0;
    let completed = 0;
    let withViolations = 0;
    for (const i of inspections) {
      if (i.status === 'scheduled') scheduled += 1;
      else if (i.status === 'in_progress') inProgress += 1;
      else if (i.status === 'completed') completed += 1;
      if (i.overall_result === 'violations_found' || i.overall_result === 'critical_halt') {
        withViolations += 1;
      }
    }
    return { total: inspections.length, scheduled, inProgress, completed, withViolations };
  }, [inspections]);

  const selectInspection = (insp: Inspection) => {
    setSelected(insp);
    const nextRemarks: Record<string, string> = {};
    for (const c of insp.checklists) {
      nextRemarks[c.id] = c.remarks || '';
    }
    setRemarksByItem(nextRemarks);
    setSummaryNotes(insp.summary_notes || '');
  };

  const handleDownloadPhoto = async (attachmentId: string, filename: string) => {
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
      if (!resolvedMineId) throw new Error('Configure and select a mine site first.');
      const checklist_items = customChecklistText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
      return (
        await api.post<Inspection>('/inspections', {
          title: title.trim(),
          category,
          mine_id: resolvedMineId,
          department_id: departmentId || null,
          location_id: locationId || null,
          inspector_id: inspectorId || user?.id,
          scheduled_at: new Date(scheduledAt).toISOString(),
          checklist_items,
        })
      ).data;
    },
    onSuccess: (created) => {
      setShowCreate(false);
      setTitle('');
      setCustomChecklistText('');
      setDepartmentId('');
      setLocationId('');
      selectInspection(created);
      flashSuccess(`Inspection ${created.inspection_code} scheduled.`);
      void qc.invalidateQueries({ queryKey: ['inspections'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const checklistMut = useMutation({
    mutationFn: async ({
      itemId,
      status,
      remarks,
    }: {
      itemId: string;
      status: string;
      remarks?: string;
    }) => api.patch(`/inspections/checklists/${itemId}`, { status, remarks }),
    onSuccess: async () => {
      const refreshed = (await api.get<{ items: Inspection[]; total: number }>('/inspections')).data;
      void qc.invalidateQueries({ queryKey: ['inspections'] });
      if (selected) {
        const updated = refreshed.items.find((i) => i.id === selected.id) || null;
        if (updated) selectInspection(updated);
      }
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  const findingMut = useMutation({
    mutationFn: async (inspectionId: string) => {
      if (findingCreateCA && !findingCaAssigneeId) {
        throw new Error('Select a responsible assignee for the corrective action.');
      }
      let photo_attachment_id: string | undefined;
      if (findingPhoto) {
        const fd = new FormData();
        fd.append('file', findingPhoto);
        fd.append('entity_type', 'inspection');
        fd.append('entity_id', inspectionId);
        photo_attachment_id = (
          await api.post<{ id: string }>('/files/upload', fd, {
            headers: { 'Content-Type': 'multipart/form-data' },
          })
        ).data.id;
      }
      return (
        await api.post<Inspection>(`/inspections/${inspectionId}/findings`, {
          title: findingTitle.trim(),
          description: findingDesc.trim(),
          severity: findingSeverity,
          is_violation: findingIsViolation,
          photo_attachment_id,
          create_corrective_action: findingCreateCA,
          action_assignee_id: findingCreateCA ? findingCaAssigneeId : null,
        })
      ).data;
    },
    onSuccess: (updated) => {
      selectInspection(updated);
      setFindingTitle('');
      setFindingDesc('');
      setFindingPhoto(null);
      setFindingCreateCA(false);
      setFindingCaAssigneeId('');
      flashSuccess('Inspection finding recorded.');
      void qc.invalidateQueries({ queryKey: ['inspections'] });
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const completeMut = useMutation({
    mutationFn: async (inspectionId: string) =>
      (
        await api.post<Inspection>(`/inspections/${inspectionId}/complete`, {
          overall_result: overallResult,
          summary_notes: summaryNotes.trim() || undefined,
        })
      ).data,
    onSuccess: (updated) => {
      selectInspection(updated);
      flashSuccess(`Inspection ${updated.inspection_code} finalized (${updated.overall_result?.replace(/_/g, ' ')}).`);
      void qc.invalidateQueries({ queryKey: ['inspections'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const hasFilters = Boolean(search.trim() || filterMineId || filterCategory || filterStatus);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Inspection Management"
        description="Schedule safety & statutory inspections, execute structured checklists, log photo-backed violations with corrective actions, and finalize reports."
        actions={
          canCreate && (
            <button
              type="button"
              onClick={() => setShowCreate((v) => !v)}
              className="gov-btn-primary text-xs"
            >
              {showCreate ? <X className="h-3.5 w-3.5" aria-hidden="true" /> : <Plus className="h-3.5 w-3.5" aria-hidden="true" />}
              {showCreate ? 'Close Form' : 'Schedule Inspection'}
            </button>
          )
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
            No mine sites are configured yet. Configure at least one mine before scheduling
            inspections.
          </span>
          {canConfigureMines && (
            <Link to="/admin" className="gov-btn-secondary shrink-0 text-xs">
              Open Administration
            </Link>
          )}
        </div>
      )}

      {/* KPI Strip */}
      <section aria-label="Inspection summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Total Inspections
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-950">{metrics.total}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Scheduled / In Progress
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-900">
            {metrics.scheduled + metrics.inProgress}
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Completed
          </div>
          <div className="mt-1 text-2xl font-bold text-status-compliant">{metrics.completed}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Violations / Critical Halt
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.withViolations > 0 ? 'text-status-critical' : 'text-slate-700'
            }`}
          >
            {metrics.withViolations}
          </div>
        </div>
      </section>

      {/* Schedule Inspection Form */}
      {showCreate && canCreate && (
        <section className="gov-card border-l-4 border-l-navy-900 p-5">
          <h2 className="text-sm font-bold text-navy-950">Schedule Mine Inspection</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="insp-title" className="gov-label">Inspection Title *</label>
              <input
                id="insp-title"
                required
                minLength={4}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Weekly Underground Ventilation & Roof Support Inspection"
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="insp-cat" className="gov-label">Category</label>
              <select
                id="insp-cat"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="gov-input"
              >
                {INSPECTION_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="insp-mine" className="gov-label">Mine Site *</label>
              <select
                id="insp-mine"
                required
                value={resolvedMineId}
                onChange={(e) => {
                  setMineId(e.target.value);
                  setDepartmentId('');
                  setLocationId('');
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
              <label htmlFor="insp-dept" className="gov-label">Department</label>
              <select
                id="insp-dept"
                value={departmentId}
                onChange={(e) => {
                  setDepartmentId(e.target.value);
                  setLocationId('');
                }}
                className="gov-input"
              >
                <option value="">— Mine-Wide —</option>
                {createDepts.map((d) => (
                  <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="insp-loc" className="gov-label">Mine Zone / Location</label>
              <select
                id="insp-loc"
                value={locationId}
                onChange={(e) => setLocationId(e.target.value)}
                className="gov-input"
              >
                <option value="">— General Mine Area —</option>
                {createLocations.map((l) => (
                  <option key={l.id} value={l.id}>{l.code} — {l.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="insp-officer" className="gov-label">Assigned Inspector *</label>
              <select
                id="insp-officer"
                value={inspectorId}
                onChange={(e) => setInspectorId(e.target.value)}
                className="gov-input"
              >
                {assignable.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name} ({u.roles.join(', ')})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="insp-date" className="gov-label">Scheduled Date & Time *</label>
              <input
                id="insp-date"
                type="datetime-local"
                required
                value={scheduledAt}
                onChange={(e) => setScheduledAt(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="insp-chk" className="gov-label">
                Custom Checklist Items (Optional — one item per line; leave blank for standard safety checklist)
              </label>
              <textarea
                id="insp-chk"
                rows={3}
                value={customChecklistText}
                onChange={(e) => setCustomChecklistText(e.target.value)}
                placeholder={'Verify flame-proof electrical enclosures\nCheck methanometer calibration certificates\nInspect roof bolting pattern spacing'}
                className="gov-input"
              />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2 lg:col-span-3">
              <button type="button" onClick={() => setShowCreate(false)} className="gov-btn-secondary">
                Cancel
              </button>
              <button
                type="submit"
                disabled={createMut.isPending || mines.length === 0}
                className="gov-btn-primary"
              >
                {createMut.isPending ? 'Scheduling...' : 'Create Inspection'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Filter Bar */}
      <section aria-label="Filter inspections" className="gov-card p-3.5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
            <input
              type="text"
              aria-label="Search inspections"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by inspection code or title..."
              className="gov-input pl-9"
            />
          </div>
          {(isSuperAdmin || mines.length > 1) && (
            <select
              aria-label="Filter by mine"
              value={filterMineId}
              onChange={(e) => setFilterMineId(e.target.value)}
              className="gov-input"
            >
              <option value="">All Mines</option>
              {mines.map((m) => (
                <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
              ))}
            </select>
          )}
          <select
            aria-label="Filter by category"
            value={filterCategory}
            onChange={(e) => setFilterCategory(e.target.value)}
            className="gov-input"
          >
            <option value="">All Categories</option>
            {INSPECTION_CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>{c.label}</option>
            ))}
          </select>
          <div className="flex items-center gap-2">
            <select
              aria-label="Filter by status"
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
              className="gov-input"
            >
              <option value="">All Statuses</option>
              <option value="scheduled">Scheduled</option>
              <option value="in_progress">In Progress</option>
              <option value="completed">Completed</option>
            </select>
            {hasFilters && (
              <button
                type="button"
                onClick={() => {
                  setSearch('');
                  setFilterMineId('');
                  setFilterCategory('');
                  setFilterStatus('');
                }}
                className="gov-btn-secondary shrink-0 px-2.5 text-xs"
              >
                Reset
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Inspections Table */}
      <section className="gov-card overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-navy-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5">Code</th>
              <th className="px-3.5 py-2.5">Inspection Title & Scope</th>
              <th className="px-3.5 py-2.5">Category</th>
              <th className="px-3.5 py-2.5">Inspector</th>
              <th className="px-3.5 py-2.5">Scheduled</th>
              <th className="px-3.5 py-2.5">Status / Result</th>
              <th className="px-3.5 py-2.5 text-right">Conduct</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {isLoading ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading inspections...
                </td>
              </tr>
            ) : isError ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-status-critical">
                  Failed to load inspections: {extractErrorMessage(queryError)}
                </td>
              </tr>
            ) : inspections.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  {hasFilters
                    ? 'No inspections match your filter criteria.'
                    : 'No inspections scheduled in scope yet.'}
                </td>
              </tr>
            ) : (
              inspections.map((insp) => (
                <tr
                  key={insp.id}
                  className={selected?.id === insp.id ? 'bg-navy-50/60' : 'hover:bg-slate-50'}
                >
                  <td className="px-3.5 py-2.5 align-top whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-navy-900">
                        {insp.inspection_code}
                      </span>
                      {insp.is_demo && (
                        <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                          DEMO
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="font-medium text-slate-900">{insp.title}</div>
                    <div className="text-[11px] text-slate-500">
                      {insp.mine_name}
                      {insp.department_name ? ` · ${insp.department_name}` : ''}
                      {insp.location_name ? ` · ${insp.location_name}` : ''} •{' '}
                      {insp.findings.length} finding(s)
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top capitalize">
                    {insp.category.replace(/_/g, ' ')}
                  </td>
                  <td className="px-3.5 py-2.5 align-top">{insp.inspector_name}</td>
                  <td className="px-3.5 py-2.5 align-top text-slate-600">
                    {new Date(insp.scheduled_at).toLocaleString('en-IN')}
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="flex flex-wrap gap-1">
                      <StatusBadge value={insp.status} />
                      {insp.overall_result && <StatusBadge value={insp.overall_result} />}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-right">
                    <button
                      type="button"
                      onClick={() => selectInspection(insp)}
                      className="gov-btn-secondary px-2.5 py-1 text-xs"
                    >
                      Open Checklist
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {/* Selected Inspection Checklist, Findings & Finalization Panel */}
      {selected && (
        <section className="gov-card border-t-4 border-t-navy-900 p-5 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-surface-border pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-bold text-navy-900">
                  {selected.inspection_code}
                </span>
                <StatusBadge value={selected.status} />
                {selected.overall_result && <StatusBadge value={selected.overall_result} />}
              </div>
              <h2 className="mt-1 text-base font-bold text-slate-900">{selected.title}</h2>
              <p className="text-xs text-slate-600">
                {selected.mine_name}
                {selected.department_name ? ` · ${selected.department_name}` : ''}
                {selected.location_name ? ` · ${selected.location_name}` : ''} • Inspector:{' '}
                {selected.inspector_name}
                {selected.completed_at
                  ? ` • Finalized ${new Date(selected.completed_at).toLocaleString('en-IN')}`
                  : ''}
              </p>
              {selected.summary_notes && (
                <p className="mt-1.5 rounded border border-surface-border bg-surface-muted px-2.5 py-1.5 text-xs text-slate-700">
                  <strong>Final Summary:</strong> {selected.summary_notes}
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSelected(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>

          {/* Checklist Items */}
          <div>
            <h3 className="mb-2 text-xs font-bold uppercase text-slate-700">
              Inspection Checklist Items ({selected.checklists.length})
            </h3>
            <div className="divide-y divide-surface-border rounded border border-surface-border">
              {selected.checklists.map((c) => (
                <div
                  key={c.id}
                  className="flex flex-col gap-2 p-3 text-xs sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex-1 space-y-1">
                    <div className="font-medium text-slate-900">
                      {c.sort_order}. {c.item_text}
                    </div>
                    {canConduct && (!isSupervisorOnly || selected.inspector_id === user?.id) && selected.status !== 'completed' ? (
                      <input
                        type="text"
                        aria-label={`Remarks for item ${c.sort_order}`}
                        value={remarksByItem[c.id] ?? ''}
                        onChange={(e) =>
                          setRemarksByItem((prev) => ({ ...prev, [c.id]: e.target.value }))
                        }
                        placeholder="Optional inspector remark (saved with Pass/Fail/N/A)..."
                        className="gov-input py-1 text-xs"
                      />
                    ) : c.remarks ? (
                      <div className="text-[11px] text-slate-600">Remark: {c.remarks}</div>
                    ) : null}
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                    <StatusBadge value={c.status} />
                    {canConduct && (!isSupervisorOnly || selected.inspector_id === user?.id) && selected.status !== 'completed' && (
                      <>
                        <button
                          type="button"
                          onClick={() =>
                            checklistMut.mutate({
                              itemId: c.id,
                              status: 'pass',
                              remarks: remarksByItem[c.id],
                            })
                          }
                          className="gov-btn-secondary px-2 py-1 text-[11px]"
                        >
                          Pass
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            checklistMut.mutate({
                              itemId: c.id,
                              status: 'fail',
                              remarks: remarksByItem[c.id],
                            })
                          }
                          className="gov-btn-accent px-2 py-1 text-[11px]"
                        >
                          Fail
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            checklistMut.mutate({
                              itemId: c.id,
                              status: 'na',
                              remarks: remarksByItem[c.id],
                            })
                          }
                          className="gov-btn-secondary px-2 py-1 text-[11px]"
                        >
                          N/A
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Findings + Complete Forms */}
          {canConduct && (!isSupervisorOnly || selected.inspector_id === user?.id) && selected.status !== 'completed' && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div className="space-y-2.5 rounded border border-surface-border bg-surface-muted p-3.5">
                <h3 className="text-xs font-bold uppercase text-navy-950">
                  Log Observation / Violation Finding
                </h3>
                <div>
                  <label htmlFor="f-title" className="gov-label">Finding Title *</label>
                  <input
                    id="f-title"
                    value={findingTitle}
                    onChange={(e) => setFindingTitle(e.target.value)}
                    placeholder="e.g., Damaged methane sensor cable near conveyor"
                    className="gov-input"
                  />
                </div>
                <div>
                  <label htmlFor="f-desc" className="gov-label">Observation Details *</label>
                  <textarea
                    id="f-desc"
                    rows={2}
                    value={findingDesc}
                    onChange={(e) => setFindingDesc(e.target.value)}
                    placeholder="Exact defect, location, immediate hazard..."
                    className="gov-input"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="f-sev" className="gov-label">Severity</label>
                    <select
                      id="f-sev"
                      value={findingSeverity}
                      onChange={(e) => setFindingSeverity(e.target.value)}
                      className="gov-input"
                    >
                      <option value="low">Low</option>
                      <option value="medium">Medium</option>
                      <option value="high">High</option>
                      <option value="critical">Critical</option>
                    </select>
                  </div>
                  <div className="flex items-end pb-2">
                    <label className="flex items-center gap-2 text-xs text-slate-800">
                      <input
                        type="checkbox"
                        checked={findingIsViolation}
                        onChange={(e) => setFindingIsViolation(e.target.checked)}
                      />
                      Statutory Violation
                    </label>
                  </div>
                </div>
                <div>
                  <label htmlFor="f-photo" className="gov-label">
                    Photo Evidence (Optional)
                  </label>
                  <input
                    id="f-photo"
                    type="file"
                    accept="image/*,application/pdf"
                    onChange={(e) => setFindingPhoto(e.target.files?.[0] || null)}
                    className="gov-input py-1.5 text-xs"
                  />
                </div>
                {canCreateCA && (
                  <div className="space-y-2 rounded border border-surface-border bg-white p-2.5">
                    <label className="flex items-center gap-2 text-xs text-slate-800">
                      <input
                        type="checkbox"
                        checked={findingCreateCA}
                        onChange={(e) => setFindingCreateCA(e.target.checked)}
                      />
                      Generate Corrective Action & assign officer
                    </label>
                    {findingCreateCA && (
                      <select
                        aria-label="Corrective action assignee"
                        value={findingCaAssigneeId}
                        onChange={(e) => setFindingCaAssigneeId(e.target.value)}
                        className="gov-input"
                      >
                        <option value="">Select assignee...</option>
                        {assignable.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.full_name} ({u.roles.join(', ')})
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                )}
                <button
                  type="button"
                  disabled={!findingTitle.trim() || !findingDesc.trim() || findingMut.isPending}
                  onClick={() => findingMut.mutate(selected.id)}
                  className="gov-btn-secondary text-xs"
                >
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  {findingMut.isPending ? 'Recording...' : 'Record Finding'}
                </button>
              </div>

              <div className="space-y-2.5 rounded border border-surface-border bg-surface-muted p-3.5">
                <h3 className="text-xs font-bold uppercase text-navy-950">Finalize Inspection</h3>
                <div>
                  <label htmlFor="insp-res" className="gov-label">Overall Result</label>
                  <select
                    id="insp-res"
                    value={overallResult}
                    onChange={(e) => setOverallResult(e.target.value)}
                    className="gov-input"
                  >
                    <option value="satisfactory">Satisfactory</option>
                    <option value="minor_observations">Minor Observations</option>
                    <option value="violations_found">Violations Found</option>
                    <option value="critical_halt">Critical Halt Recommended</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="insp-sum" className="gov-label">Summary Notes</label>
                  <textarea
                    id="insp-sum"
                    rows={4}
                    value={summaryNotes}
                    onChange={(e) => setSummaryNotes(e.target.value)}
                    placeholder="Overall site readiness, follow-up recommendations, and mine management directives..."
                    className="gov-input"
                  />
                </div>
                <button
                  type="button"
                  disabled={completeMut.isPending}
                  onClick={() => completeMut.mutate(selected.id)}
                  className="gov-btn-primary text-xs"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  {completeMut.isPending ? 'Finalizing...' : 'Complete & Lock Inspection'}
                </button>
              </div>
            </div>
          )}

          {/* Recorded Findings */}
          {selected.findings.length > 0 && (
            <div>
              <h3 className="mb-2 flex items-center gap-1.5 text-xs font-bold uppercase text-slate-700">
                <ClipboardCheck className="h-3.5 w-3.5" aria-hidden="true" />
                Recorded Findings ({selected.findings.length})
              </h3>
              <ul className="space-y-2">
                {selected.findings.map((f) => (
                  <li
                    key={f.id}
                    className="flex flex-wrap items-start justify-between gap-3 rounded border border-surface-border p-3 text-xs"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-slate-900">{f.title}</span>
                        <StatusBadge value={f.severity} />
                        {f.is_violation && (
                          <span className="rounded border border-red-200 bg-status-critical-bg px-1.5 py-0.5 text-[10px] font-semibold uppercase text-status-critical">
                            Violation
                          </span>
                        )}
                      </div>
                      <p className="text-slate-600">{f.description}</p>
                      {f.corrective_action_code && (
                        <div className="inline-flex items-center gap-1.5 rounded bg-navy-50 px-2 py-0.5 text-[11px] font-medium text-navy-900">
                          <span>Linked CA: {f.corrective_action_code}</span>
                          {f.corrective_action_status && (
                            <StatusBadge value={f.corrective_action_status} />
                          )}
                          {f.corrective_action_assignee && (
                            <span className="text-slate-600">
                              ({f.corrective_action_assignee})
                            </span>
                          )}
                          <Link to="/corrective-actions" className="underline">
                            View
                          </Link>
                        </div>
                      )}
                    </div>
                    {f.photo_attachment_id && f.photo_filename && (
                      <button
                        type="button"
                        onClick={() =>
                          void handleDownloadPhoto(f.photo_attachment_id!, f.photo_filename!)
                        }
                        className="gov-btn-secondary shrink-0 px-2.5 py-1 text-xs"
                      >
                        <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        Photo
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
