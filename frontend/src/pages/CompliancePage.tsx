import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  ClipboardList,
  Download,
  FileCheck2,
  FileText,
  Plus,
  Search,
  Upload,
  X,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import type { Department, LinkedCorrectiveAction, Mine } from '@/types';

interface ComplianceRequirement {
  id: string;
  code: string;
  title: string;
  regulatory_category: string;
  authority_reference: string;
  description: string;
  frequency: string;
}

interface ComplianceRecord {
  id: string;
  requirement_id: string;
  requirement_code: string;
  requirement_title: string;
  regulatory_category: string;
  authority_reference: string;
  mine_id: string;
  mine_name?: string | null;
  department_id?: string | null;
  department_name?: string | null;
  responsible_officer_id?: string | null;
  responsible_officer_name?: string | null;
  status: string;
  last_review_date?: string | null;
  next_review_date?: string | null;
  expiry_date?: string | null;
  remarks?: string | null;
  evidence_count: number;
  is_demo: boolean;
  linked_corrective_actions: LinkedCorrectiveAction[];
}

interface ComplianceEvidenceItem {
  id: string;
  title: string;
  notes?: string | null;
  submitted_by?: string | null;
  submitted_at: string;
  attachment_id?: string | null;
  attachment_filename?: string | null;
  attachment_size_bytes?: number | null;
}

interface AssignableUser {
  id: string;
  full_name: string;
  roles: string[];
}

export function CompliancePage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const canManageReqs = hasPermission('compliance:manage_requirements');
  const canSubmitEvidence = hasPermission('compliance:submit_evidence');
  const canReview = hasPermission('compliance:review');
  const canConfigureMines = hasPermission('admin:mines');

  // Filter state
  const [search, setSearch] = useState('');
  const [filterMineId, setFilterMineId] = useState('');
  const [filterStatus, setFilterStatus] = useState('');

  // Panel / feedback state
  const [showNewReq, setShowNewReq] = useState(false);
  const [showAssignRec, setShowAssignRec] = useState(false);
  const [selected, setSelected] = useState<ComplianceRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create requirement form
  const [reqCode, setReqCode] = useState('');
  const [reqTitle, setReqTitle] = useState('');
  const [reqCat, setReqCat] = useState('Ventilation & Gas Safety');
  const [reqRef, setReqRef] = useState('');
  const [reqFreq, setReqFreq] = useState('quarterly');
  const [reqDesc, setReqDesc] = useState('');

  // Create compliance record form
  const [recReqId, setRecReqId] = useState('');
  const [recMineId, setRecMineId] = useState(user?.mine_id || '');
  const [recDeptId, setRecDeptId] = useState('');
  const [recOfficerId, setRecOfficerId] = useState('');
  const [recNextReview, setRecNextReview] = useState('');
  const [recExpiry, setRecExpiry] = useState('');
  const [recRemarks, setRecRemarks] = useState('');

  // Evidence submission & review forms
  const [evTitle, setEvTitle] = useState('');
  const [evNotes, setEvNotes] = useState('');
  const [evFile, setEvFile] = useState<File | null>(null);
  const [reviewStatus, setReviewStatus] = useState('compliant');
  const [reviewNextDate, setReviewNextDate] = useState('');
  const [reviewExpiryDate, setReviewExpiryDate] = useState('');
  const [reviewRemarks, setReviewRemarks] = useState('');
  const [reviewCreateCA, setReviewCreateCA] = useState(true);
  const [reviewCaAssigneeId, setReviewCaAssigneeId] = useState('');

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Queries
  const { data: reqs = [] } = useQuery({
    queryKey: ['compliance-requirements'],
    queryFn: async () => (await api.get<ComplianceRequirement[]>('/compliance/requirements')).data,
  });

  const { data: recordsData, isLoading, isError, error: queryError } = useQuery({
    queryKey: ['compliance-records', search, filterMineId, filterStatus],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (filterMineId) qs.set('mine_id', filterMineId);
      if (filterStatus) qs.set('status', filterStatus);
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      return (await api.get<{ items: ComplianceRecord[]; total: number }>(`/compliance/records${suffix}`)).data;
    },
  });

  const { data: evidenceItems = [], isLoading: loadingEvidence } = useQuery({
    queryKey: ['compliance-evidence', selected?.id],
    enabled: Boolean(selected?.id),
    queryFn: async () =>
      (await api.get<ComplianceEvidenceItem[]>(`/compliance/records/${selected!.id}/evidence`)).data,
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
    enabled: canManageReqs || canReview,
    queryFn: async () => (await api.get<AssignableUser[]>('/admin/assignable-users')).data,
  });

  const records = useMemo(() => recordsData?.items ?? [], [recordsData?.items]);
  const resolvedRecMine = recMineId || mines[0]?.id || '';
  const recDepts = useMemo(
    () => departments.filter((d) => d.mine_id === resolvedRecMine && d.is_active),
    [departments, resolvedRecMine]
  );

  const metrics = useMemo(() => {
    let compliant = 0;
    let nonCompliant = 0;
    let pending = 0;
    for (const r of records) {
      if (r.status === 'compliant') compliant += 1;
      else if (r.status === 'non_compliant' || r.status === 'expired') nonCompliant += 1;
      else pending += 1;
    }
    return { total: records.length, compliant, nonCompliant, pending };
  }, [records]);

  const selectRecord = (rec: ComplianceRecord) => {
    setSelected(rec);
    setReviewStatus(rec.status === 'pending_evidence' ? 'compliant' : rec.status);
    setReviewNextDate(rec.next_review_date || '');
    setReviewExpiryDate(rec.expiry_date || '');
    setReviewRemarks(rec.remarks || '');
    setReviewCaAssigneeId(rec.responsible_officer_id || '');
    setReviewCreateCA(true);
  };

  const handleDownloadAttachment = async (attachmentId: string, filename: string) => {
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
  const createReqMut = useMutation({
    mutationFn: async () =>
      (
        await api.post<{ id: string; code: string; title: string }>('/compliance/requirements', {
          code: reqCode.trim(),
          title: reqTitle.trim(),
          regulatory_category: reqCat.trim(),
          authority_reference: reqRef.trim(),
          description: reqDesc.trim(),
          frequency: reqFreq,
        })
      ).data,
    onSuccess: (created) => {
      setShowNewReq(false);
      setReqCode('');
      setReqTitle('');
      setReqRef('');
      setReqDesc('');
      setRecReqId(created.id);
      flashSuccess(
        `Requirement '${created.code}' added to catalog. Use "Track for Mine" to assign it to a mine.`
      );
      void qc.invalidateQueries({ queryKey: ['compliance-requirements'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const createRecMut = useMutation({
    mutationFn: async () => {
      const targetReq = recReqId || reqs[0]?.id;
      if (!targetReq) throw new Error('Define a regulatory requirement first.');
      if (!resolvedRecMine) throw new Error('Configure and select a mine site first.');
      return (
        await api.post<ComplianceRecord>('/compliance/records', {
          requirement_id: targetReq,
          mine_id: resolvedRecMine,
          department_id: recDeptId || null,
          responsible_officer_id: recOfficerId || null,
          next_review_date: recNextReview || null,
          expiry_date: recExpiry || null,
          remarks: recRemarks.trim() || null,
        })
      ).data;
    },
    onSuccess: (created) => {
      setShowAssignRec(false);
      setRecDeptId('');
      setRecOfficerId('');
      setRecNextReview('');
      setRecExpiry('');
      setRecRemarks('');
      selectRecord(created);
      flashSuccess(`Compliance tracking record created for '${created.requirement_code}'.`);
      void qc.invalidateQueries({ queryKey: ['compliance-records'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const submitEvidenceMut = useMutation({
    mutationFn: async (recordId: string) => {
      let attachment_id: string | undefined;
      if (evFile) {
        const fd = new FormData();
        fd.append('file', evFile);
        fd.append('entity_type', 'compliance');
        fd.append('entity_id', recordId);
        attachment_id = (
          await api.post<{ id: string }>('/files/upload', fd, {
            headers: { 'Content-Type': 'multipart/form-data' },
          })
        ).data.id;
      }
      return (
        await api.post<{ id: string; status: string }>(`/compliance/records/${recordId}/evidence`, {
          title: evTitle.trim(),
          notes: evNotes.trim() || undefined,
          attachment_id,
        })
      ).data;
    },
    onSuccess: (res) => {
      setEvTitle('');
      setEvNotes('');
      setEvFile(null);
      if (selected) {
        setSelected({
          ...selected,
          status: res.status,
          evidence_count: selected.evidence_count + 1,
        });
      }
      flashSuccess('Compliance evidence submitted for officer review.');
      void qc.invalidateQueries({ queryKey: ['compliance-evidence', selected?.id] });
      void qc.invalidateQueries({ queryKey: ['compliance-records'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const reviewMut = useMutation({
    mutationFn: async (recordId: string) =>
      (
        await api.post<ComplianceRecord>(`/compliance/records/${recordId}/review`, {
          status: reviewStatus,
          remarks: reviewRemarks.trim() || undefined,
          next_review_date: reviewNextDate || null,
          expiry_date: reviewExpiryDate || null,
          create_corrective_action: reviewStatus === 'non_compliant' && reviewCreateCA,
          action_assignee_id:
            reviewStatus === 'non_compliant' && reviewCreateCA && reviewCaAssigneeId
              ? reviewCaAssigneeId
              : null,
        })
      ).data,
    onSuccess: (updated) => {
      selectRecord(updated);
      flashSuccess(
        `Compliance record ${updated.requirement_code} updated to '${updated.status.replace(/_/g, ' ')}'.`
      );
      void qc.invalidateQueries({ queryKey: ['compliance-records'] });
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const hasFilters = Boolean(search.trim() || filterMineId || filterStatus);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Statutory Compliance Registry"
        description="Track regulatory requirements (e.g., CMR 2017, Mines Act 1952), evidence documents, officer reviews, and non-compliance remediation actions. Platform tracking aids governance and does not guarantee statutory compliance."
        actions={
          canManageReqs && (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => {
                  setShowAssignRec(false);
                  setShowNewReq((v) => !v);
                }}
                className="gov-btn-secondary text-xs"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                Define Requirement
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowNewReq(false);
                  setShowAssignRec((v) => !v);
                }}
                className="gov-btn-primary text-xs"
              >
                <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                Track for Mine
              </button>
            </div>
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

      {canManageReqs && mines.length === 0 && (
        <div className="flex items-center justify-between gap-3 rounded border border-amber-300 bg-status-warning-bg p-3.5 text-xs text-status-warning">
          <span>
            No mine sites are configured yet. Configure at least one mine before tracking mine
            compliance records.
          </span>
          {canConfigureMines && (
            <Link to="/admin" className="gov-btn-secondary shrink-0 text-xs">
              Open Administration
            </Link>
          )}
        </div>
      )}

      {/* KPI Strip */}
      <section aria-label="Compliance summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Tracked Records
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-950">{metrics.total}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Compliant
          </div>
          <div className="mt-1 text-2xl font-bold text-status-compliant">{metrics.compliant}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Pending Evidence / Review
          </div>
          <div className="mt-1 text-2xl font-bold text-status-warning">{metrics.pending}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Non-Compliant / Expired
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.nonCompliant > 0 ? 'text-status-critical' : 'text-slate-700'
            }`}
          >
            {metrics.nonCompliant}
          </div>
        </div>
      </section>

      {/* Define Requirement Panel */}
      {showNewReq && canManageReqs && (
        <section className="gov-card border-l-4 border-l-navy-900 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy-950">Define Statutory Regulatory Requirement</h2>
            <button type="button" onClick={() => setShowNewReq(false)} className="gov-btn-secondary text-xs">
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createReqMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div>
              <label htmlFor="req-code" className="gov-label">Code *</label>
              <input
                id="req-code"
                required
                minLength={3}
                value={reqCode}
                onChange={(e) => setReqCode(e.target.value)}
                placeholder="CMR-2017-R180"
                className="gov-input uppercase"
              />
            </div>
            <div>
              <label htmlFor="req-cat" className="gov-label">Regulatory Category *</label>
              <input
                id="req-cat"
                required
                value={reqCat}
                onChange={(e) => setReqCat(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="req-freq" className="gov-label">Review Frequency</label>
              <select
                id="req-freq"
                value={reqFreq}
                onChange={(e) => setReqFreq(e.target.value)}
                className="gov-input"
              >
                <option value="daily">Daily</option>
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
                <option value="annual">Annual</option>
                <option value="statutory">Statutory / As Applicable</option>
              </select>
            </div>
            <div className="sm:col-span-2">
              <label htmlFor="req-title" className="gov-label">Requirement Title *</label>
              <input
                id="req-title"
                required
                minLength={4}
                value={reqTitle}
                onChange={(e) => setReqTitle(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="req-ref" className="gov-label">Authoritative Citation *</label>
              <input
                id="req-ref"
                required
                value={reqRef}
                onChange={(e) => setReqRef(e.target.value)}
                placeholder="Coal Mines Regulations 2017 - Reg. ..."
                className="gov-input"
              />
            </div>
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="req-desc" className="gov-label">Requirement Description *</label>
              <textarea
                id="req-desc"
                required
                minLength={5}
                rows={2}
                value={reqDesc}
                onChange={(e) => setReqDesc(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2 lg:col-span-3">
              <button type="button" onClick={() => setShowNewReq(false)} className="gov-btn-secondary">
                Cancel
              </button>
              <button type="submit" disabled={createReqMut.isPending} className="gov-btn-primary">
                {createReqMut.isPending ? 'Saving...' : 'Save Requirement'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Track Requirement for Mine Panel */}
      {showAssignRec && canManageReqs && (
        <section className="gov-card border-l-4 border-l-industrial-orange p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy-950">Track Compliance Requirement for Mine</h2>
            <button type="button" onClick={() => setShowAssignRec(false)} className="gov-btn-secondary text-xs">
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createRecMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div className="sm:col-span-2 lg:col-span-3">
              <label htmlFor="rec-req" className="gov-label">Regulatory Requirement *</label>
              <select
                id="rec-req"
                required
                value={recReqId || reqs[0]?.id || ''}
                onChange={(e) => setRecReqId(e.target.value)}
                disabled={reqs.length === 0}
                className="gov-input"
              >
                {reqs.length === 0 ? (
                  <option value="">Define a requirement first</option>
                ) : (
                  reqs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.code} — {r.title} ({r.authority_reference})
                    </option>
                  ))
                )}
              </select>
            </div>
            <div>
              <label htmlFor="rec-mine" className="gov-label">Mine Site *</label>
              <select
                id="rec-mine"
                required
                value={resolvedRecMine}
                onChange={(e) => {
                  setRecMineId(e.target.value);
                  setRecDeptId('');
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
              <label htmlFor="rec-dept" className="gov-label">Department</label>
              <select
                id="rec-dept"
                value={recDeptId}
                onChange={(e) => setRecDeptId(e.target.value)}
                className="gov-input"
              >
                <option value="">— Mine-Wide —</option>
                {recDepts.map((d) => (
                  <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="rec-off" className="gov-label">Responsible Officer</label>
              <select
                id="rec-off"
                value={recOfficerId}
                onChange={(e) => setRecOfficerId(e.target.value)}
                className="gov-input"
              >
                <option value="">— Unassigned —</option>
                {assignable.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name} ({u.roles.join(', ')})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="rec-next" className="gov-label">Next Review Date</label>
              <input
                id="rec-next"
                type="date"
                value={recNextReview}
                onChange={(e) => setRecNextReview(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="rec-exp" className="gov-label">Certificate / Permit Expiry Date</label>
              <input
                id="rec-exp"
                type="date"
                value={recExpiry}
                onChange={(e) => setRecExpiry(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="rec-rem" className="gov-label">Remarks</label>
              <input
                id="rec-rem"
                value={recRemarks}
                onChange={(e) => setRecRemarks(e.target.value)}
                placeholder="Initial filing notes..."
                className="gov-input"
              />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2 lg:col-span-3">
              <button type="button" onClick={() => setShowAssignRec(false)} className="gov-btn-secondary">
                Cancel
              </button>
              <button
                type="submit"
                disabled={createRecMut.isPending || reqs.length === 0 || mines.length === 0}
                className="gov-btn-primary"
              >
                {createRecMut.isPending ? 'Creating...' : 'Create Compliance Record'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Filter Bar */}
      <section aria-label="Filter compliance records" className="gov-card p-3.5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
            <input
              type="text"
              aria-label="Search compliance records"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search requirement code, title, citation, or category..."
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
          <div className="flex items-center gap-2">
            <select
              aria-label="Filter by status"
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
              className="gov-input"
            >
              <option value="">All Statuses</option>
              <option value="compliant">Compliant</option>
              <option value="under_review">Under Review</option>
              <option value="pending_evidence">Pending Evidence</option>
              <option value="non_compliant">Non-Compliant</option>
              <option value="expired">Expired</option>
            </select>
            {hasFilters && (
              <button
                type="button"
                onClick={() => {
                  setSearch('');
                  setFilterMineId('');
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

      {/* Compliance Records Table */}
      <section className="gov-card overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-navy-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5">Code</th>
              <th className="px-3.5 py-2.5">Requirement & Citation</th>
              <th className="px-3.5 py-2.5">Mine / Dept / Officer</th>
              <th className="px-3.5 py-2.5">Status</th>
              <th className="px-3.5 py-2.5">Expiry / Next Review</th>
              <th className="px-3.5 py-2.5">Evidence & CAs</th>
              <th className="px-3.5 py-2.5 text-right">Manage</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {isLoading ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading compliance records...
                </td>
              </tr>
            ) : isError ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-status-critical">
                  Failed to load compliance records: {extractErrorMessage(queryError)}
                </td>
              </tr>
            ) : records.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  {hasFilters
                    ? 'No compliance records match your filter criteria.'
                    : 'No statutory compliance records tracked in scope yet.'}
                </td>
              </tr>
            ) : (
              records.map((rec) => (
                <tr
                  key={rec.id}
                  className={selected?.id === rec.id ? 'bg-navy-50/60' : 'hover:bg-slate-50'}
                >
                  <td className="px-3.5 py-2.5 align-top whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-navy-900">
                        {rec.requirement_code}
                      </span>
                      {rec.is_demo && (
                        <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                          DEMO
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="font-medium text-slate-900">{rec.requirement_title}</div>
                    <div className="text-[11px] text-slate-500">{rec.authority_reference}</div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="text-slate-900">
                      {rec.mine_name}
                      {rec.department_name ? ` · ${rec.department_name}` : ''}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Officer: {rec.responsible_officer_name || 'Unassigned'}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <StatusBadge value={rec.status} />
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-slate-600">
                    {rec.expiry_date || rec.next_review_date || '—'}
                  </td>
                  <td className="px-3.5 py-2.5 align-top tabular-nums">
                    <div>{rec.evidence_count} evidence</div>
                    {(rec.linked_corrective_actions?.length ?? 0) > 0 && (
                      <div className="text-[11px] font-medium text-navy-800">
                        {rec.linked_corrective_actions.length} linked CA
                      </div>
                    )}
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-right">
                    <button
                      type="button"
                      onClick={() => selectRecord(rec)}
                      className="gov-btn-secondary px-2.5 py-1 text-xs"
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {/* Selected Compliance Record Detail, Evidence Repository & Review Workspace */}
      {selected && (
        <section className="gov-card border-t-4 border-t-navy-900 p-5 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-surface-border pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-bold text-navy-900">
                  {selected.requirement_code}
                </span>
                <StatusBadge value={selected.status} />
                <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-700">
                  {selected.regulatory_category}
                </span>
              </div>
              <h2 className="mt-1 text-base font-bold text-slate-900">
                {selected.requirement_title}
              </h2>
              <p className="text-xs text-slate-600">
                {selected.authority_reference} • {selected.mine_name}
                {selected.department_name ? ` · ${selected.department_name}` : ''} • Officer:{' '}
                {selected.responsible_officer_name || 'Unassigned'}
              </p>
              {selected.remarks && (
                <p className="mt-1.5 rounded border border-surface-border bg-surface-muted px-2.5 py-1.5 text-xs text-slate-700">
                  <strong>Latest Review Remarks:</strong> {selected.remarks}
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

          {/* Submitted Evidence List & Linked Corrective Actions */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded border border-surface-border bg-white p-3.5 space-y-2.5">
              <h3 className="text-xs font-bold uppercase tracking-wide text-navy-950">
                Submitted Evidence Repository ({evidenceItems.length})
              </h3>
              {loadingEvidence ? (
                <p className="text-xs text-slate-500">Loading submitted evidence...</p>
              ) : evidenceItems.length === 0 ? (
                <p className="text-xs text-slate-500">
                  No compliance evidence documents have been uploaded for this record yet.
                </p>
              ) : (
                <ul className="divide-y divide-surface-border rounded border border-surface-border">
                  {evidenceItems.map((ev) => (
                    <li
                      key={ev.id}
                      className="flex items-start justify-between gap-2 px-3 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-900">{ev.title}</div>
                        {ev.notes && <div className="mt-0.5 text-slate-600">{ev.notes}</div>}
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          Submitted by {ev.submitted_by || 'Officer'} on{' '}
                          {new Date(ev.submitted_at).toLocaleString('en-IN')}
                        </div>
                      </div>
                      {ev.attachment_id && ev.attachment_filename && (
                        <button
                          type="button"
                          onClick={() =>
                            void handleDownloadAttachment(
                              ev.attachment_id!,
                              ev.attachment_filename!
                            )
                          }
                          className="gov-btn-secondary shrink-0 px-2 py-1 text-xs"
                        >
                          <Download className="h-3.5 w-3.5" aria-hidden="true" />
                          Download
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded border border-surface-border bg-white p-3.5 space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-navy-950">
                  <ClipboardList className="h-3.5 w-3.5" aria-hidden="true" />
                  Linked Corrective Actions ({selected.linked_corrective_actions?.length ?? 0})
                </h3>
                <Link
                  to="/corrective-actions"
                  className="text-xs font-medium text-navy-800 hover:underline"
                >
                  Open Actions →
                </Link>
              </div>
              {!selected.linked_corrective_actions?.length ? (
                <p className="text-xs text-slate-500">
                  No corrective actions linked. Marking a record Non-Compliant below can generate
                  and assign a corrective action automatically.
                </p>
              ) : (
                <ul className="divide-y divide-surface-border rounded border border-surface-border">
                  {selected.linked_corrective_actions.map((ca) => (
                    <li key={ca.id} className="px-3 py-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-navy-900">
                          {ca.action_code}
                        </span>
                        <StatusBadge value={ca.status} />
                      </div>
                      <div className="mt-0.5 font-medium text-slate-800">{ca.title}</div>
                      <div className="text-[11px] text-slate-500">
                        Assigned to {ca.assignee_name || 'Officer'} · Due{' '}
                        {new Date(ca.due_date).toLocaleDateString('en-IN')}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          {/* Evidence Upload & Officer Review Controls */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {canSubmitEvidence && (
              <div className="space-y-2.5 rounded border border-surface-border bg-surface-muted p-3.5">
                <h3 className="text-xs font-bold uppercase text-navy-950">
                  Upload Compliance Evidence
                </h3>
                <div>
                  <label htmlFor="ev-title" className="gov-label">Document / Register Title *</label>
                  <input
                    id="ev-title"
                    type="text"
                    value={evTitle}
                    onChange={(e) => setEvTitle(e.target.value)}
                    placeholder="e.g., Q4 Ventilation Survey Register"
                    className="gov-input"
                  />
                </div>
                <div>
                  <label htmlFor="ev-notes" className="gov-label">Submission Notes</label>
                  <input
                    id="ev-notes"
                    type="text"
                    value={evNotes}
                    onChange={(e) => setEvNotes(e.target.value)}
                    placeholder="Inspection period, certificate number..."
                    className="gov-input"
                  />
                </div>
                <div>
                  <label htmlFor="ev-file" className="gov-label">Supporting File (PDF / Image / CSV)</label>
                  <input
                    id="ev-file"
                    type="file"
                    accept="image/*,application/pdf,.csv,.txt,.docx,.xlsx"
                    onChange={(e) => setEvFile(e.target.files?.[0] || null)}
                    className="gov-input py-1.5 text-xs"
                  />
                </div>
                <button
                  type="button"
                  disabled={!evTitle.trim() || submitEvidenceMut.isPending}
                  onClick={() => submitEvidenceMut.mutate(selected.id)}
                  className="gov-btn-primary text-xs"
                >
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  {submitEvidenceMut.isPending ? 'Submitting...' : 'Submit Evidence'}
                </button>
              </div>
            )}

            {canReview && (
              <div className="space-y-2.5 rounded border border-surface-border bg-surface-muted p-3.5">
                <h3 className="text-xs font-bold uppercase text-navy-950">
                  Compliance Officer Review Decision
                </h3>
                <div>
                  <label htmlFor="rev-status" className="gov-label">Assessment Status</label>
                  <select
                    id="rev-status"
                    value={reviewStatus}
                    onChange={(e) => setReviewStatus(e.target.value)}
                    className="gov-input"
                  >
                    <option value="compliant">Compliant</option>
                    <option value="under_review">Under Review</option>
                    <option value="pending_evidence">Pending Evidence</option>
                    <option value="non_compliant">Non-Compliant</option>
                    <option value="expired">Expired</option>
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="rev-next" className="gov-label">Next Review Date</label>
                    <input
                      id="rev-next"
                      type="date"
                      value={reviewNextDate}
                      onChange={(e) => setReviewNextDate(e.target.value)}
                      className="gov-input"
                    />
                  </div>
                  <div>
                    <label htmlFor="rev-exp" className="gov-label">Expiry Date</label>
                    <input
                      id="rev-exp"
                      type="date"
                      value={reviewExpiryDate}
                      onChange={(e) => setReviewExpiryDate(e.target.value)}
                      className="gov-input"
                    />
                  </div>
                </div>
                <div>
                  <label htmlFor="rev-rem" className="gov-label">Audit Review Remarks</label>
                  <textarea
                    id="rev-rem"
                    rows={2}
                    value={reviewRemarks}
                    onChange={(e) => setReviewRemarks(e.target.value)}
                    placeholder="Verification findings or deficiency details..."
                    className="gov-input"
                  />
                </div>
                {reviewStatus === 'non_compliant' && (
                  <div className="space-y-2 rounded border border-amber-300 bg-white p-2.5">
                    <label className="flex items-center gap-2 text-xs text-slate-800">
                      <input
                        type="checkbox"
                        checked={reviewCreateCA}
                        onChange={(e) => setReviewCreateCA(e.target.checked)}
                      />
                      Generate Corrective Action automatically
                    </label>
                    {reviewCreateCA && (
                      <div>
                        <label htmlFor="rev-asgn" className="gov-label">Action Assignee</label>
                        <select
                          id="rev-asgn"
                          value={reviewCaAssigneeId}
                          onChange={(e) => setReviewCaAssigneeId(e.target.value)}
                          className="gov-input"
                        >
                          <option value="">
                            {selected.responsible_officer_name
                              ? `Default (${selected.responsible_officer_name})`
                              : 'Select assignee...'}
                          </option>
                          {assignable.map((u) => (
                            <option key={u.id} value={u.id}>
                              {u.full_name} ({u.roles.join(', ')})
                            </option>
                          ))}
                        </select>
                      </div>
                    )}
                  </div>
                )}
                <button
                  type="button"
                  disabled={reviewMut.isPending}
                  onClick={() => reviewMut.mutate(selected.id)}
                  className="gov-btn-accent text-xs"
                >
                  <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                  {reviewMut.isPending ? 'Recording...' : 'Record Compliance Decision'}
                </button>
              </div>
            )}
          </div>
        </section>
      )}

      {/* Regulatory Catalog */}
      {reqs.length > 0 && (
        <section className="gov-card p-4">
          <h2 className="mb-3 text-xs font-bold uppercase tracking-wide text-slate-600">
            Configured Regulatory Catalog ({reqs.length})
          </h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {reqs.map((r) => (
              <div key={r.id} className="rounded border border-surface-border p-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-navy-950">
                    {r.code} — {r.title}
                  </span>
                  <span className="rounded bg-navy-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-navy-800">
                    {r.frequency}
                  </span>
                </div>
                <div className="mt-0.5 text-[11px] font-medium text-industrial-orange">
                  {r.authority_reference}
                </div>
                <p className="mt-1 text-slate-600">{r.description}</p>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
