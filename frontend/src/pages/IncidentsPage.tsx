import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  ClipboardList,
  Download,
  Eye,
  FileText,
  Paperclip,
  Plus,
  Search,
  Upload,
  UserCheck,
  X,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import {
  INCIDENT_CATEGORIES,
  INCIDENT_CATEGORY_LABELS,
  type Department,
  type Incident,
  type IncidentAttachment,
  type Mine,
  type MineLocation,
} from '@/types';

interface AssignableUser {
  id: string;
  full_name: string;
  email?: string;
  roles: string[];
}

interface StagedAttachment {
  id: string;
  original_filename: string;
  file_size_bytes: number;
}

const ALLOWED_TRANSITIONS: Record<string, string[]> = {
  reported: ['under_review', 'assigned', 'investigation', 'action_required'],
  under_review: ['assigned', 'investigation', 'action_required', 'resolved'],
  assigned: ['investigation', 'action_required', 'pending_verification'],
  investigation: ['assigned', 'action_required', 'pending_verification', 'resolved'],
  action_required: ['pending_verification', 'investigation'],
  pending_verification: ['resolved', 'action_required', 'closed'],
  resolved: ['closed', 'action_required'],
  closed: [],
};

const TRANSITION_LABELS: Record<string, string> = {
  under_review: 'Under Review',
  assigned: 'Assigned',
  investigation: 'Under Investigation',
  action_required: 'Action Required',
  pending_verification: 'Pending Verification',
  resolved: 'Resolved (Verify)',
  closed: 'Closed (Archive)',
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function defaultDueDateInput(): string {
  const d = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
  return d.toISOString().slice(0, 10);
}

export function IncidentsPage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const canCreate = hasPermission('incidents:create');
  const canEdit = hasPermission('incidents:edit');
  const canAssign = hasPermission('incidents:assign');
  const canInvestigate = hasPermission('incidents:investigate');
  const canVerify = hasPermission('incidents:verify');
  const canClose = hasPermission('incidents:close');
  const canSubmitEvidence = hasPermission('corrective_actions:submit_evidence');
  const canCreateCA = hasPermission('corrective_actions:create');
  const canConfigureMines = hasPermission('admin:mines');
  const canUploadIncidentEvidence =
    canCreate || canEdit || canInvestigate || canVerify || canSubmitEvidence;

  // Filters & pagination
  const [search, setSearch] = useState('');
  const [mineFilter, setMineFilter] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 15;

  // UI panels & feedback
  const [showCreate, setShowCreate] = useState(false);
  const [selected, setSelected] = useState<Incident | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create incident form state
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('unsafe_working_conditions');
  const [severity, setSeverity] = useState('medium');
  const [priority, setPriority] = useState('medium');
  const [mineId, setMineId] = useState(user?.mine_id || '');
  const [departmentId, setDepartmentId] = useState(user?.department_id || '');
  const [locationId, setLocationId] = useState(user?.assigned_location_id || '');
  const [stagedAttachments, setStagedAttachments] = useState<StagedAttachment[]>([]);
  const [uploadingStaged, setUploadingStaged] = useState(false);

  // Detail panel state
  const [assignUserId, setAssignUserId] = useState('');
  const [assignRole, setAssignRole] = useState('supervisor');
  const [assignNotes, setAssignNotes] = useState('');
  const [transitionStatus, setTransitionStatus] = useState('');
  const [transitionNotes, setTransitionNotes] = useState('');

  // Investigation / Edit panel state
  const [editCategory, setEditCategory] = useState('');
  const [editSeverity, setEditSeverity] = useState('');
  const [editPriority, setEditPriority] = useState('');
  const [editInvestigationNotes, setEditInvestigationNotes] = useState('');
  const [editResolutionSummary, setEditResolutionSummary] = useState('');
  const [uploadingDetailFile, setUploadingDetailFile] = useState(false);

  // Quick Create Corrective Action state
  const [showCreateCA, setShowCreateCA] = useState(false);
  const [caTitle, setCaTitle] = useState('');
  const [caDescription, setCaDescription] = useState('');
  const [caAssigneeId, setCaAssigneeId] = useState('');
  const [caPriority, setCaPriority] = useState('high');
  const [caDueDate, setCaDueDate] = useState(defaultDueDateInput());

  const flashSuccess = (msg: string) => {
    setFormError(null);
    setNotice(msg);
  };

  const syncSelectedFields = (inc: Incident) => {
    setSelected(inc);
    setEditCategory(inc.category);
    setEditSeverity(inc.severity);
    setEditPriority(inc.priority);
    setEditInvestigationNotes(inc.investigation_notes || '');
    setEditResolutionSummary(inc.resolution_summary || '');
    setTransitionStatus('');
    setTransitionNotes('');
    setShowCreateCA(false);
    setCaTitle(`Remediation: ${inc.title}`.slice(0, 200));
    setCaDescription(`Corrective action required for incident ${inc.incident_number}.`);
    setCaPriority(inc.severity === 'critical' ? 'urgent' : inc.priority || 'high');
    setCaDueDate(defaultDueDateInput());
  };

  // Queries
  const { data, isLoading, isError, error: queryError } = useQuery({
    queryKey: ['incidents', search, mineFilter, categoryFilter, statusFilter, severityFilter, page],
    queryFn: async () => {
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (search.trim()) params.set('search', search.trim());
      if (mineFilter) params.set('mine_id', mineFilter);
      if (categoryFilter) params.set('category', categoryFilter);
      if (statusFilter) params.set('status', statusFilter);
      if (severityFilter) params.set('severity', severityFilter);
      return (await api.get<{ items: Incident[]; total: number; page: number; page_size: number }>(`/incidents?${params}`)).data;
    },
  });

  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
  });

  const resolvedCreateMine = mineId || mines[0]?.id || '';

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
    enabled: canAssign || canCreateCA,
    queryFn: async () => (await api.get<AssignableUser[]>('/admin/assignable-users')).data,
  });

  const createDepts = useMemo(
    () => departments.filter((d) => d.mine_id === resolvedCreateMine && d.is_active),
    [departments, resolvedCreateMine]
  );

  const createLocations = useMemo(
    () =>
      locations.filter(
        (l) =>
          l.mine_id === resolvedCreateMine &&
          l.is_active &&
          (!departmentId || !l.department_id || l.department_id === departmentId)
      ),
    [locations, resolvedCreateMine, departmentId]
  );

  const incidents = useMemo(() => data?.items ?? [], [data?.items]);
  const totalCount = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const pageMetrics = useMemo(() => {
    let open = 0;
    let highCritOpen = 0;
    let pendingVerif = 0;
    for (const i of incidents) {
      const isOpen = i.status !== 'resolved' && i.status !== 'closed';
      if (isOpen) open += 1;
      if (isOpen && (i.severity === 'critical' || i.severity === 'high')) highCritOpen += 1;
      if (i.status === 'pending_verification') pendingVerif += 1;
    }
    return { total: totalCount, open, highCritOpen, pendingVerif };
  }, [incidents, totalCount]);

  // Valid next transitions for selected incident intersected with user's RBAC permissions
  const validNextTransitions = useMemo(() => {
    if (!selected) return [];
    const allowed = ALLOWED_TRANSITIONS[selected.status] ?? [];
    return allowed.filter((st) => {
      if (st === 'assigned') return canAssign;
      if (st === 'under_review') return canInvestigate || canAssign || canEdit;
      if (st === 'investigation' || st === 'action_required') {
        return canInvestigate || canAssign;
      }
      if (st === 'pending_verification') return canEdit || canSubmitEvidence;
      if (st === 'resolved') return canVerify;
      if (st === 'closed') return canClose;
      return false;
    });
  }, [selected, canAssign, canInvestigate, canEdit, canSubmitEvidence, canVerify, canClose]);

  const refreshSelectedIncident = async (incidentId: string) => {
    const fresh = (await api.get<Incident>(`/incidents/${incidentId}`)).data;
    syncSelectedFields(fresh);
    void qc.invalidateQueries({ queryKey: ['incidents'] });
    void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
  };

  // Upload attachment before creating incident
  const handleStageFile = async (file: File | null) => {
    if (!file) return;
    setFormError(null);
    setUploadingStaged(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('entity_type', 'incident');
      const res = (
        await api.post<StagedAttachment>('/files/upload', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        })
      ).data;
      setStagedAttachments((prev) => [...prev, res]);
    } catch (err) {
      setFormError(extractErrorMessage(err));
    } finally {
      setUploadingStaged(false);
    }
  };

  // Upload attachment directly onto an existing incident
  const handleDetailFileUpload = async (file: File | null) => {
    if (!file || !selected) return;
    setFormError(null);
    setUploadingDetailFile(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('entity_type', 'incident');
      fd.append('entity_id', selected.id);
      await api.post('/files/upload', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      await refreshSelectedIncident(selected.id);
      flashSuccess(`Attached '${file.name}' to ${selected.incident_number}.`);
    } catch (err) {
      setFormError(extractErrorMessage(err));
    } finally {
      setUploadingDetailFile(false);
    }
  };

  const handleDownloadAttachment = async (att: IncidentAttachment) => {
    try {
      const res = await api.get(`/files/${att.id}/download`, { responseType: 'blob' });
      const blobUrl = window.URL.createObjectURL(res.data);
      const link = document.createElement('a');
      link.href = blobUrl;
      link.download = att.original_filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(blobUrl);
    } catch (err) {
      setFormError(extractErrorMessage(err));
    }
  };

  // Mutations
  const createMut = useMutation({
    mutationFn: async () => {
      if (!resolvedCreateMine) throw new Error('Create and select a mine site first.');
      return (
        await api.post<Incident>('/incidents', {
          title: title.trim(),
          description: description.trim(),
          category,
          severity,
          priority,
          mine_id: resolvedCreateMine,
          department_id: departmentId || null,
          location_id: locationId || null,
          attachment_ids: stagedAttachments.map((a) => a.id),
        })
      ).data;
    },
    onSuccess: (created) => {
      setShowCreate(false);
      setTitle('');
      setDescription('');
      setStagedAttachments([]);
      syncSelectedFields(created);
      flashSuccess(`Incident ${created.incident_number} reported successfully.`);
      void qc.invalidateQueries({ queryKey: ['incidents'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setFormError(extractErrorMessage(err));
    },
  });

  const updateIncidentMut = useMutation({
    mutationFn: async () => {
      if (!selected) throw new Error('No incident selected.');
      const payload: Record<string, string | null> = {};
      if (canEdit) {
        payload.category = editCategory;
        payload.severity = editSeverity;
        payload.priority = editPriority;
      }
      if (canInvestigate) {
        payload.investigation_notes = editInvestigationNotes.trim() || null;
      }
      if (canInvestigate || canVerify || canEdit) {
        payload.resolution_summary = editResolutionSummary.trim() || null;
      }
      return (await api.patch<Incident>(`/incidents/${selected.id}`, payload)).data;
    },
    onSuccess: (updated) => {
      syncSelectedFields(updated);
      flashSuccess(`Updated investigation & details for ${updated.incident_number}.`);
      void qc.invalidateQueries({ queryKey: ['incidents'] });
    },
    onError: (err) => {
      setNotice(null);
      setFormError(extractErrorMessage(err));
    },
  });

  const assignMut = useMutation({
    mutationFn: async ({
      id,
      assigned_to,
      assignment_role,
      notes,
    }: {
      id: string;
      assigned_to: string;
      assignment_role: string;
      notes: string;
    }) =>
      (
        await api.post<Incident>(`/incidents/${id}/assign`, {
          assigned_to,
          assignment_role,
          notes: notes.trim() || undefined,
        })
      ).data,
    onSuccess: (updated) => {
      syncSelectedFields(updated);
      setAssignUserId('');
      setAssignNotes('');
      flashSuccess(`Assigned ${updated.incident_number} to ${updated.assignee_name || 'officer'}.`);
      void qc.invalidateQueries({ queryKey: ['incidents'] });
    },
    onError: (err) => {
      setNotice(null);
      setFormError(extractErrorMessage(err));
    },
  });

  const transitionMut = useMutation({
    mutationFn: async ({
      id,
      new_status,
      notes,
    }: {
      id: string;
      new_status: string;
      notes: string;
    }) =>
      (
        await api.post<Incident>(`/incidents/${id}/transition`, {
          new_status,
          notes: notes.trim() || undefined,
          resolution_summary:
            new_status === 'resolved' || new_status === 'closed'
              ? notes.trim() || editResolutionSummary.trim() || undefined
              : undefined,
        })
      ).data,
    onSuccess: (updated) => {
      syncSelectedFields(updated);
      flashSuccess(`Incident ${updated.incident_number} transitioned to '${updated.status.replace(/_/g, ' ')}'.`);
      void qc.invalidateQueries({ queryKey: ['incidents'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setFormError(extractErrorMessage(err));
    },
  });

  const createCaMut = useMutation({
    mutationFn: async () => {
      if (!selected) throw new Error('No incident selected.');
      if (!caAssigneeId) throw new Error('Select an assignee for the corrective action.');
      return (
        await api.post('/corrective-actions', {
          title: caTitle.trim(),
          description: caDescription.trim(),
          source_type: 'incident',
          incident_id: selected.id,
          mine_id: selected.mine_id,
          department_id: selected.department_id || null,
          assigned_to: caAssigneeId,
          priority: caPriority,
          due_date: new Date(`${caDueDate}T18:00:00Z`).toISOString(),
        })
      ).data;
    },
    onSuccess: async (created: { action_code: string }) => {
      if (selected) {
        await refreshSelectedIncident(selected.id);
      }
      setShowCreateCA(false);
      setCaAssigneeId('');
      flashSuccess(`Corrective Action ${created.action_code} created and linked to incident.`);
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
    },
    onError: (err) => {
      setNotice(null);
      setFormError(extractErrorMessage(err));
    },
  });

  const hasActiveFilters = Boolean(
    search.trim() || mineFilter || categoryFilter || statusFilter || severityFilter
  );

  const clearFilters = () => {
    setSearch('');
    setMineFilter('');
    setCategoryFilter('');
    setStatusFilter('');
    setSeverityFilter('');
    setPage(1);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Safety Incident Management"
        description="Structured hazard reporting, evidence attachment, investigation notes, corrective action linkage, and resolution verification."
        actions={
          canCreate && (
            <button
              type="button"
              onClick={() => {
                setFormError(null);
                setShowCreate((v) => !v);
              }}
              className="gov-btn-accent"
            >
              {showCreate ? <X className="h-4 w-4" aria-hidden="true" /> : <Plus className="h-4 w-4" aria-hidden="true" />}
              {showCreate ? 'Close Report Form' : 'Report New Incident'}
            </button>
          )
        }
      />

      {formError && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div className="flex-1">{formError}</div>
          <button type="button" onClick={() => setFormError(null)} className="hover:underline">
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
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              No mine sites are configured yet. Configure at least one mine before reporting safety
              incidents.
            </span>
          </div>
          {canConfigureMines && (
            <Link to="/admin" className="gov-btn-secondary shrink-0 text-xs">
              Open Administration
            </Link>
          )}
        </div>
      )}

      {/* KPI Strip */}
      <section aria-label="Incident summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Matching Incidents
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-950">{pageMetrics.total}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Open (Current Page)
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-900">{pageMetrics.open}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Critical / High Open
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              pageMetrics.highCritOpen > 0 ? 'text-status-critical' : 'text-slate-700'
            }`}
          >
            {pageMetrics.highCritOpen}
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Pending Verification
          </div>
          <div className="mt-1 text-2xl font-bold text-status-warning">
            {pageMetrics.pendingVerif}
          </div>
        </div>
      </section>

      {/* Report New Incident Form */}
      {showCreate && canCreate && (
        <section className="gov-card border-l-4 border-l-industrial-orange p-5">
          <h2 className="text-sm font-bold text-navy-950">Submit Safety Incident / Hazard Report</h2>
          <p className="mt-0.5 text-xs text-slate-600">
            Provide clear field observations and optional supporting photographs or inspection logs.
            Responsible safety officers and mine management are notified immediately.
          </p>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              createMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="inc-title" className="gov-label">
                Incident Title <span className="text-status-critical">*</span>
              </label>
              <input
                id="inc-title"
                required
                minLength={4}
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Brief summary of the safety incident or hazard"
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="inc-cat" className="gov-label">
                Category <span className="text-status-critical">*</span>
              </label>
              <select
                id="inc-cat"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="gov-input"
              >
                {INCIDENT_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="inc-sev" className="gov-label">
                Severity
              </label>
              <select
                id="inc-sev"
                value={severity}
                onChange={(e) => setSeverity(e.target.value)}
                className="gov-input"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
            </div>

            <div>
              <label htmlFor="inc-pri" className="gov-label">
                Priority
              </label>
              <select
                id="inc-pri"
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
              <label htmlFor="inc-mine" className="gov-label">
                Mine Site <span className="text-status-critical">*</span>
              </label>
              <select
                id="inc-mine"
                required
                value={resolvedCreateMine}
                onChange={(e) => {
                  setMineId(e.target.value);
                  setDepartmentId('');
                  setLocationId('');
                }}
                disabled={mines.length === 0}
                className="gov-input"
              >
                {mines.length === 0 ? (
                  <option value="">No mines available</option>
                ) : (
                  mines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.code} — {m.name}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div>
              <label htmlFor="inc-dept" className="gov-label">
                Department
              </label>
              <select
                id="inc-dept"
                value={departmentId}
                onChange={(e) => {
                  setDepartmentId(e.target.value);
                  setLocationId('');
                }}
                disabled={!resolvedCreateMine}
                className="gov-input"
              >
                <option value="">— Select department (optional) —</option>
                {createDepts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} — {d.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="inc-loc" className="gov-label">
                Mine Zone / Location
              </label>
              <select
                id="inc-loc"
                value={locationId}
                onChange={(e) => setLocationId(e.target.value)}
                disabled={!resolvedCreateMine}
                className="gov-input"
              >
                <option value="">— Select zone (optional) —</option>
                {createLocations.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="inc-desc" className="gov-label">
                Detailed Observation <span className="text-status-critical">*</span>
              </label>
              <textarea
                id="inc-desc"
                required
                minLength={8}
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Describe exact seam/bench location, conditions observed, personnel affected, and immediate containment..."
                className="gov-input"
              />
            </div>

            {/* Staged Attachments */}
            <div className="sm:col-span-2 lg:col-span-3 rounded border border-surface-border bg-surface-muted p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-xs font-semibold text-navy-950">
                  <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                  Supporting Evidence Attachments (Optional)
                </span>
                <label className="gov-btn-secondary cursor-pointer px-2.5 py-1 text-xs">
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  {uploadingStaged ? 'Uploading...' : 'Attach Photo / PDF'}
                  <input
                    type="file"
                    className="sr-only"
                    accept="image/*,application/pdf,.csv,.txt"
                    disabled={uploadingStaged}
                    onChange={(e) => {
                      void handleStageFile(e.target.files?.[0] ?? null);
                      e.target.value = '';
                    }}
                  />
                </label>
              </div>
              {stagedAttachments.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {stagedAttachments.map((att) => (
                    <li
                      key={att.id}
                      className="flex items-center justify-between rounded bg-white px-2.5 py-1.5 text-xs border border-surface-border"
                    >
                      <span className="truncate text-slate-800">
                        {att.original_filename}{' '}
                        <span className="text-slate-500">({formatFileSize(att.file_size_bytes)})</span>
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setStagedAttachments((prev) => prev.filter((x) => x.id !== att.id))
                        }
                        className="ml-2 text-status-critical hover:underline"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="sm:col-span-2 lg:col-span-3 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="gov-btn-secondary"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={createMut.isPending || uploadingStaged || mines.length === 0}
                className="gov-btn-primary"
              >
                {createMut.isPending ? 'Submitting...' : 'Submit Incident Report'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Filter Bar */}
      <section aria-label="Filter incidents" className="gov-card p-3.5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2">
            <Search
              className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
              aria-hidden="true"
            />
            <input
              type="text"
              aria-label="Search incidents"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search by incident ID, title, or observation..."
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
                <option key={m.id} value={m.id}>
                  {m.code} — {m.name}
                </option>
              ))}
            </select>
          )}

          <select
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setPage(1);
            }}
            className="gov-input"
          >
            <option value="">All Categories</option>
            {INCIDENT_CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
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
            <option value="reported">Reported</option>
            <option value="under_review">Under Review</option>
            <option value="assigned">Assigned</option>
            <option value="investigation">Investigation</option>
            <option value="action_required">Action Required</option>
            <option value="pending_verification">Pending Verification</option>
            <option value="resolved">Resolved</option>
            <option value="closed">Closed</option>
          </select>

          <div className="flex items-center gap-2">
            <select
              aria-label="Filter by severity"
              value={severityFilter}
              onChange={(e) => {
                setSeverityFilter(e.target.value);
                setPage(1);
              }}
              className="gov-input"
            >
              <option value="">All Severities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={clearFilters}
                className="gov-btn-secondary shrink-0 px-2.5 text-xs"
              >
                Reset
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Incidents Table */}
      <section className="gov-card overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-navy-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5 font-semibold">Incident No.</th>
              <th className="px-3.5 py-2.5 font-semibold">Title & Location</th>
              <th className="px-3.5 py-2.5 font-semibold">Category</th>
              <th className="px-3.5 py-2.5 font-semibold">Severity</th>
              <th className="px-3.5 py-2.5 font-semibold">Status</th>
              <th className="px-3.5 py-2.5 font-semibold">Assignee & Links</th>
              <th className="px-3.5 py-2.5 font-semibold text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {isLoading ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading incidents...
                </td>
              </tr>
            ) : isError ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-status-critical">
                  Failed to load incidents: {extractErrorMessage(queryError)}
                </td>
              </tr>
            ) : !incidents.length ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  {hasActiveFilters
                    ? 'No incidents match your filter criteria.'
                    : 'No safety incidents recorded in scope yet.'}
                </td>
              </tr>
            ) : (
              incidents.map((inc) => (
                <tr
                  key={inc.id}
                  className={
                    selected?.id === inc.id ? 'bg-navy-50/60' : 'hover:bg-slate-50'
                  }
                >
                  <td className="px-3.5 py-3 align-top whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-navy-900">
                        {inc.incident_number}
                      </span>
                      {inc.is_demo && (
                        <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                          DEMO
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      {new Date(inc.reported_at).toLocaleDateString('en-IN')}
                    </div>
                  </td>
                  <td className="px-3.5 py-3 align-top">
                    <div className="font-medium text-slate-900">{inc.title}</div>
                    <div className="text-[11px] text-slate-500">
                      {inc.mine_name}
                      {inc.department_name ? ` · ${inc.department_name}` : ''}
                      {inc.location_name ? ` · ${inc.location_name}` : ''} • Reported by{' '}
                      {inc.reporter_name || 'Officer'}
                    </div>
                  </td>
                  <td className="px-3.5 py-3 align-top text-slate-700">
                    {INCIDENT_CATEGORY_LABELS[inc.category] || inc.category.replace(/_/g, ' ')}
                  </td>
                  <td className="px-3.5 py-3 align-top">
                    <StatusBadge value={inc.severity} />
                  </td>
                  <td className="px-3.5 py-3 align-top">
                    <StatusBadge value={inc.status} />
                  </td>
                  <td className="px-3.5 py-3 align-top text-slate-700">
                    <div>{inc.assignee_name || 'Unassigned'}</div>
                    <div className="mt-0.5 flex flex-wrap gap-2 text-[11px] text-slate-500">
                      {(inc.attachments?.length ?? 0) > 0 && (
                        <span className="inline-flex items-center gap-0.5">
                          <Paperclip className="h-3 w-3" aria-hidden="true" />
                          {inc.attachments.length}
                        </span>
                      )}
                      {(inc.linked_corrective_actions?.length ?? 0) > 0 && (
                        <span className="inline-flex items-center gap-0.5 text-navy-800 font-medium">
                          <ClipboardList className="h-3 w-3" aria-hidden="true" />
                          {inc.linked_corrective_actions.length} CA
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3.5 py-3 align-top text-right">
                    <button
                      type="button"
                      onClick={() => {
                        setFormError(null);
                        syncSelectedFields(inc);
                      }}
                      className="gov-btn-secondary px-2.5 py-1 text-xs"
                    >
                      <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                      Inspect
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
              Showing page {page} of {totalPages} ({totalCount} total incidents)
            </span>
            <div className="flex items-center gap-2">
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

      {/* Selected Incident Detail, Investigation, Attachments & Linked CA Workspace */}
      {selected && (
        <section className="gov-card border-t-4 border-t-navy-900 p-5 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-surface-border pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-bold text-navy-800">
                  {selected.incident_number}
                </span>
                <StatusBadge value={selected.severity} />
                <StatusBadge value={selected.status} />
                <span className="rounded bg-navy-50 px-2 py-0.5 text-[11px] font-medium text-navy-900">
                  Priority: {selected.priority.toUpperCase()}
                </span>
                <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-700">
                  {INCIDENT_CATEGORY_LABELS[selected.category] || selected.category.replace(/_/g, ' ')}
                </span>
                {selected.is_demo && (
                  <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                    DEMO
                  </span>
                )}
              </div>
              <h2 className="mt-1.5 text-base font-bold text-slate-900">{selected.title}</h2>
              <div className="mt-1 text-xs text-slate-600">
                {selected.mine_name}
                {selected.department_name ? ` · ${selected.department_name}` : ''}
                {selected.location_name ? ` · ${selected.location_name}` : ''} • Reported by{' '}
                <span className="font-medium text-slate-800">{selected.reporter_name || 'Officer'}</span> on{' '}
                {new Date(selected.reported_at).toLocaleString('en-IN')}
                {selected.assignee_name ? (
                  <>
                    {' '}
                    • Assigned to{' '}
                    <span className="font-medium text-navy-900">{selected.assignee_name}</span>
                  </>
                ) : null}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setSelected(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              Close Panel
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2 space-y-3">
              <div>
                <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">
                  Field Observation & Incident Description
                </h3>
                <p className="mt-1 whitespace-pre-wrap text-sm text-slate-800">
                  {selected.description}
                </p>
              </div>

              {selected.investigation_notes && (
                <div className="rounded border border-blue-200 bg-status-info-bg p-3">
                  <h4 className="text-xs font-bold uppercase tracking-wide text-navy-900">
                    Investigation Findings & Root Cause Notes
                  </h4>
                  <p className="mt-1 whitespace-pre-wrap text-xs text-slate-800">
                    {selected.investigation_notes}
                  </p>
                </div>
              )}

              {selected.resolution_summary && (
                <div className="rounded border border-emerald-200 bg-status-compliant-bg p-3">
                  <h4 className="text-xs font-bold uppercase tracking-wide text-status-compliant">
                    Resolution & Verification Summary
                  </h4>
                  <p className="mt-1 whitespace-pre-wrap text-xs text-slate-800">
                    {selected.resolution_summary}
                  </p>
                </div>
              )}
            </div>

            {/* Metadata & Lifecycle Timestamps */}
            <div className="rounded border border-surface-border bg-surface-muted p-3.5 text-xs space-y-2">
              <h3 className="font-bold uppercase tracking-wide text-navy-950">Lifecycle Record</h3>
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">Reported At</span>
                <span className="font-medium text-slate-800">
                  {new Date(selected.reported_at).toLocaleString('en-IN')}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">Resolved At</span>
                <span className="font-medium text-slate-800">
                  {selected.resolved_at
                    ? new Date(selected.resolved_at).toLocaleString('en-IN')
                    : 'Pending'}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">Closed At</span>
                <span className="font-medium text-slate-800">
                  {selected.closed_at
                    ? new Date(selected.closed_at).toLocaleString('en-IN')
                    : 'Open'}
                </span>
              </div>
              {selected.ai_detection_event_id && (
                <div className="pt-1 border-t border-surface-border text-[11px] text-navy-800">
                  Escalated from AI Safety Detection Event
                </div>
              )}
            </div>
          </div>

          {/* Evidence Attachments & Linked Corrective Actions */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* Evidence Attachments */}
            <div className="rounded border border-surface-border bg-white p-3.5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-navy-950">
                  <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                  Evidence Attachments ({selected.attachments?.length ?? 0})
                </h3>
                {canUploadIncidentEvidence && selected.status !== 'closed' && (
                  <label className="gov-btn-secondary cursor-pointer px-2.5 py-1 text-xs">
                    <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                    {uploadingDetailFile ? 'Uploading...' : 'Add File'}
                    <input
                      type="file"
                      className="sr-only"
                      accept="image/*,application/pdf,.csv,.txt"
                      disabled={uploadingDetailFile}
                      onChange={(e) => {
                        void handleDetailFileUpload(e.target.files?.[0] ?? null);
                        e.target.value = '';
                      }}
                    />
                  </label>
                )}
              </div>

              {!selected.attachments?.length ? (
                <p className="text-xs text-slate-500">No evidence files attached to this incident.</p>
              ) : (
                <ul className="divide-y divide-surface-border rounded border border-surface-border">
                  {selected.attachments.map((att) => (
                    <li
                      key={att.id}
                      className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-slate-900">
                          {att.original_filename}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {formatFileSize(att.file_size_bytes)} · Uploaded by{' '}
                          {att.uploader_name || 'User'} ·{' '}
                          {new Date(att.created_at).toLocaleDateString('en-IN')}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleDownloadAttachment(att)}
                        className="gov-btn-secondary shrink-0 px-2 py-1 text-xs"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        Download
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Linked Corrective Actions */}
            <div className="rounded border border-surface-border bg-white p-3.5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-navy-950">
                  <ClipboardList className="h-3.5 w-3.5" aria-hidden="true" />
                  Linked Corrective Actions ({selected.linked_corrective_actions?.length ?? 0})
                </h3>
                <div className="flex items-center gap-2">
                  {canCreateCA && selected.status !== 'closed' && (
                    <button
                      type="button"
                      onClick={() => setShowCreateCA((v) => !v)}
                      className="gov-btn-primary px-2.5 py-1 text-xs"
                    >
                      <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      {showCreateCA ? 'Cancel' : 'Create CA'}
                    </button>
                  )}
                  <Link
                    to="/corrective-actions"
                    className="text-xs font-medium text-navy-800 hover:underline"
                  >
                    View All
                  </Link>
                </div>
              </div>

              {showCreateCA && canCreateCA && selected.status !== 'closed' && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    createCaMut.mutate();
                  }}
                  className="rounded border border-navy-200 bg-navy-50/40 p-3 space-y-2.5 text-xs"
                >
                  <div>
                    <label htmlFor="inc-ca-title" className="gov-label">
                      Action Title *
                    </label>
                    <input
                      id="inc-ca-title"
                      required
                      minLength={4}
                      maxLength={200}
                      value={caTitle}
                      onChange={(e) => setCaTitle(e.target.value)}
                      className="gov-input"
                    />
                  </div>
                  <div>
                    <label htmlFor="inc-ca-desc" className="gov-label">
                      Required Remediation *
                    </label>
                    <textarea
                      id="inc-ca-desc"
                      required
                      minLength={5}
                      rows={2}
                      value={caDescription}
                      onChange={(e) => setCaDescription(e.target.value)}
                      className="gov-input"
                    />
                  </div>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div>
                      <label htmlFor="inc-ca-assignee" className="gov-label">
                        Assign To *
                      </label>
                      <select
                        id="inc-ca-assignee"
                        required
                        value={caAssigneeId}
                        onChange={(e) => setCaAssigneeId(e.target.value)}
                        className="gov-input"
                      >
                        <option value="">Select officer...</option>
                        {assignable.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.full_name} ({u.roles.join(', ')})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label htmlFor="inc-ca-pri" className="gov-label">
                        Priority
                      </label>
                      <select
                        id="inc-ca-pri"
                        value={caPriority}
                        onChange={(e) => setCaPriority(e.target.value)}
                        className="gov-input"
                      >
                        <option value="low">Low</option>
                        <option value="medium">Medium</option>
                        <option value="high">High</option>
                        <option value="urgent">Urgent</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="inc-ca-due" className="gov-label">
                        Due Date *
                      </label>
                      <input
                        id="inc-ca-due"
                        type="date"
                        required
                        value={caDueDate}
                        onChange={(e) => setCaDueDate(e.target.value)}
                        className="gov-input"
                      />
                    </div>
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="submit"
                      disabled={createCaMut.isPending}
                      className="gov-btn-primary px-3 py-1 text-xs"
                    >
                      {createCaMut.isPending ? 'Creating...' : 'Assign Corrective Action'}
                    </button>
                  </div>
                </form>
              )}

              {!selected.linked_corrective_actions?.length ? (
                <p className="text-xs text-slate-500">
                  No corrective actions linked to this incident yet.
                </p>
              ) : (
                <ul className="divide-y divide-surface-border rounded border border-surface-border">
                  {selected.linked_corrective_actions.map((ca) => (
                    <li key={ca.id} className="px-3 py-2 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-navy-900">
                          {ca.action_code}
                        </span>
                        <div className="flex items-center gap-1.5">
                          <StatusBadge value={ca.priority} />
                          <StatusBadge value={ca.status} />
                        </div>
                      </div>
                      <div className="mt-0.5 font-medium text-slate-800">{ca.title}</div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        Assigned to {ca.assignee_name || 'Supervisor'} · Due{' '}
                        <span className={ca.is_overdue ? 'font-semibold text-status-critical' : ''}>
                          {new Date(ca.due_date).toLocaleDateString('en-IN')}
                          {ca.is_overdue ? ' (Overdue)' : ''}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          {/* Workflow Controls: Investigation Notes, Assignment, and Status Transition */}
          {selected.status === 'closed' ? (
            <div className="rounded border border-slate-300 bg-slate-50 p-3 text-xs text-slate-700">
              This incident is <strong>Closed</strong> and archived as an immutable governance
              record. Further edits, reassignments, or status transitions are disabled.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              {/* Investigation Notes & Classification Editor */}
              {(canEdit || canInvestigate || canVerify) && (
                <div className="rounded border border-surface-border bg-surface-muted p-3.5 space-y-2.5 lg:col-span-1">
                  <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-navy-950">
                    <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                    Investigation Notes & Details
                  </h3>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      updateIncidentMut.mutate();
                    }}
                    className="space-y-2.5"
                  >
                    {canEdit && (
                      <div className="grid grid-cols-1 gap-2">
                        <div>
                          <label htmlFor="ed-cat" className="gov-label">
                            Category
                          </label>
                          <select
                            id="ed-cat"
                            value={editCategory}
                            onChange={(e) => setEditCategory(e.target.value)}
                            className="gov-input"
                          >
                            {INCIDENT_CATEGORIES.map((c) => (
                              <option key={c.value} value={c.value}>
                                {c.label}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <label htmlFor="ed-sev" className="gov-label">
                              Severity
                            </label>
                            <select
                              id="ed-sev"
                              value={editSeverity}
                              onChange={(e) => setEditSeverity(e.target.value)}
                              className="gov-input"
                            >
                              <option value="low">Low</option>
                              <option value="medium">Medium</option>
                              <option value="high">High</option>
                              <option value="critical">Critical</option>
                            </select>
                          </div>
                          <div>
                            <label htmlFor="ed-pri" className="gov-label">
                              Priority
                            </label>
                            <select
                              id="ed-pri"
                              value={editPriority}
                              onChange={(e) => setEditPriority(e.target.value)}
                              className="gov-input"
                            >
                              <option value="low">Low</option>
                              <option value="medium">Medium</option>
                              <option value="high">High</option>
                              <option value="urgent">Urgent</option>
                            </select>
                          </div>
                        </div>
                      </div>
                    )}

                    {canInvestigate && (
                      <div>
                        <label htmlFor="ed-inv" className="gov-label">
                          Investigation Notes
                        </label>
                        <textarea
                          id="ed-inv"
                          rows={2}
                          value={editInvestigationNotes}
                          onChange={(e) => setEditInvestigationNotes(e.target.value)}
                          placeholder="Root cause, witness statements, inspection observations..."
                          className="gov-input"
                        />
                      </div>
                    )}

                    <div>
                      <label htmlFor="ed-res" className="gov-label">
                        Resolution Summary
                      </label>
                      <textarea
                        id="ed-res"
                        rows={2}
                        value={editResolutionSummary}
                        onChange={(e) => setEditResolutionSummary(e.target.value)}
                        placeholder="Containment steps, remediation confirmation..."
                        className="gov-input"
                      />
                    </div>

                    <button
                      type="submit"
                      disabled={updateIncidentMut.isPending}
                      className="gov-btn-primary w-full justify-center text-xs"
                    >
                      {updateIncidentMut.isPending ? 'Saving...' : 'Save Investigation Record'}
                    </button>
                  </form>
                </div>
              )}

              {/* Assign Responsible Officer */}
              {canAssign && (
                <div className="rounded border border-surface-border bg-surface-muted p-3.5 space-y-2.5">
                  <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-navy-950">
                    <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    Assign Responsible Officer
                  </h3>
                  <div>
                    <label htmlFor="asgn-user" className="gov-label">
                      Personnel
                    </label>
                    <select
                      id="asgn-user"
                      value={assignUserId}
                      onChange={(e) => setAssignUserId(e.target.value)}
                      className="gov-input"
                    >
                      <option value="">Select personnel...</option>
                      {assignable.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.full_name} ({u.roles.join(', ')})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="asgn-role" className="gov-label">
                      Assignment Role
                    </label>
                    <select
                      id="asgn-role"
                      value={assignRole}
                      onChange={(e) => setAssignRole(e.target.value)}
                      className="gov-input"
                    >
                      <option value="investigator">Lead Investigator</option>
                      <option value="supervisor">Site Supervisor</option>
                      <option value="remediation_lead">Remediation Lead</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="asgn-notes" className="gov-label">
                      Assignment Instructions
                    </label>
                    <input
                      id="asgn-notes"
                      type="text"
                      value={assignNotes}
                      onChange={(e) => setAssignNotes(e.target.value)}
                      placeholder="Optional directive..."
                      className="gov-input"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={!assignUserId || assignMut.isPending}
                    onClick={() =>
                      assignMut.mutate({
                        id: selected.id,
                        assigned_to: assignUserId,
                        assignment_role: assignRole,
                        notes: assignNotes,
                      })
                    }
                    className="gov-btn-primary w-full justify-center text-xs"
                  >
                    {assignMut.isPending ? 'Assigning...' : 'Assign Incident'}
                  </button>
                </div>
              )}

              {/* Workflow Status Transition */}
              {validNextTransitions.length > 0 && (
                <div className="rounded border border-surface-border bg-surface-muted p-3.5 space-y-2.5">
                  <h3 className="text-xs font-bold uppercase tracking-wide text-navy-950">
                    Workflow Status Transition
                  </h3>
                  <div>
                    <label htmlFor="tr-status" className="gov-label">
                      Next Valid Status
                    </label>
                    <select
                      id="tr-status"
                      value={transitionStatus}
                      onChange={(e) => setTransitionStatus(e.target.value)}
                      className="gov-input"
                    >
                      <option value="">Select next status...</option>
                      {validNextTransitions.map((st) => (
                        <option key={st} value={st}>
                          {TRANSITION_LABELS[st] || st.replace(/_/g, ' ')}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="tr-notes" className="gov-label">
                      Transition / Verification Remarks
                    </label>
                    <textarea
                      id="tr-notes"
                      rows={2}
                      value={transitionNotes}
                      onChange={(e) => setTransitionNotes(e.target.value)}
                      placeholder="Investigation findings, corrective verification, or closure justification..."
                      className="gov-input"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={!transitionStatus || transitionMut.isPending}
                    onClick={() =>
                      transitionMut.mutate({
                        id: selected.id,
                        new_status: transitionStatus,
                        notes: transitionNotes,
                      })
                    }
                    className="gov-btn-accent w-full justify-center text-xs"
                  >
                    {transitionMut.isPending ? 'Updating...' : 'Update Incident Status'}
                  </button>
                </div>
              )}
            </div>
          )}

          {/* History Timeline */}
          <div>
            <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-600">
              Incident Audit & Transition History
            </h3>
            <div className="divide-y divide-surface-border rounded border border-surface-border">
              {selected.history.map((h) => (
                <div
                  key={h.id}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                >
                  <div>
                    <span className="font-semibold capitalize text-navy-900">
                      {h.action.replace(/_/g, ' ')}
                    </span>
                    {h.notes && <span className="text-slate-600"> — {h.notes}</span>}
                    <div className="text-[11px] text-slate-500">
                      By {h.actor_name || 'Officer'}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge value={h.new_status} />
                    <span className="text-[11px] text-slate-500">
                      {new Date(h.created_at).toLocaleString('en-IN')}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
