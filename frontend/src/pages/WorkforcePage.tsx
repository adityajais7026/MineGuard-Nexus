import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  Edit3,
  Info,
  Link2,
  Plus,
  Search,
  Users,
  X,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import type { AdminUser, Department, Mine, MineLocation, WorkerProfile } from '@/types';

type ShiftType = 'day' | 'evening' | 'night';
type MedicalStatus = 'fit' | 'restricted' | 'unfit' | 'pending';
type WorkerStatus = 'active' | 'on_leave' | 'inactive';

function getTrainingStatus(validUntil?: string | null): {
  label: string;
  tone: 'ok' | 'warn' | 'expired' | 'none';
} {
  if (!validUntil) {
    return { label: 'Not Recorded', tone: 'none' };
  }
  const target = new Date(`${validUntil}T00:00:00`);
  if (Number.isNaN(target.getTime())) {
    return { label: validUntil, tone: 'none' };
  }
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffDays = Math.round((target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
  const formatted = target.toLocaleDateString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  });
  if (diffDays < 0) {
    return { label: `${formatted} (Expired)`, tone: 'expired' };
  }
  if (diffDays <= 30) {
    return { label: `${formatted} (${diffDays}d left)`, tone: 'warn' };
  }
  return { label: formatted, tone: 'ok' };
}

export function WorkforcePage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const canManage = hasPermission('workforce:manage');
  const canReadAdminUsers = hasPermission('admin:users');
  const canConfigureMines = hasPermission('admin:mines');
  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const isWorkerOnly =
    Boolean(user?.roles.includes('worker')) && (user?.roles.length ?? 0) === 1;
  const isRedactedPersonalView =
    !isSuperAdmin &&
    !isWorkerOnly &&
    !user?.roles.some((r) => ['mine_manager', 'safety_officer'].includes(r));

  // Filter state
  const [search, setSearch] = useState('');
  const [filterMineId, setFilterMineId] = useState('');
  const [filterDeptId, setFilterDeptId] = useState('');
  const [filterShift, setFilterShift] = useState('');
  const [filterStatus, setFilterStatus] = useState('');

  // Panel / banner state
  const [showCreate, setShowCreate] = useState(false);
  const [editingWorker, setEditingWorker] = useState<WorkerProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create form state
  const [empId, setEmpId] = useState('');
  const [fullName, setFullName] = useState('');
  const [designation, setDesignation] = useState('');
  const [shift, setShift] = useState<ShiftType>('day');
  const [mineId, setMineId] = useState(user?.mine_id || '');
  const [deptId, setDeptId] = useState('');
  const [locId, setLocId] = useState('');
  const [contactNumber, setContactNumber] = useState('');
  const [emergencyContact, setEmergencyContact] = useState('');
  const [trainingValidUntil, setTrainingValidUntil] = useState('');
  const [medicalStatus, setMedicalStatus] = useState<MedicalStatus>('fit');
  const [linkedUserId, setLinkedUserId] = useState('');

  // Edit form state
  const [editFullName, setEditFullName] = useState('');
  const [editDesignation, setEditDesignation] = useState('');
  const [editShift, setEditShift] = useState<ShiftType>('day');
  const [editMineId, setEditMineId] = useState('');
  const [editDeptId, setEditDeptId] = useState('');
  const [editLocId, setEditLocId] = useState('');
  const [editContactNumber, setEditContactNumber] = useState('');
  const [editEmergencyContact, setEditEmergencyContact] = useState('');
  const [editTrainingValidUntil, setEditTrainingValidUntil] = useState('');
  const [editMedicalStatus, setEditMedicalStatus] = useState<MedicalStatus>('fit');
  const [editStatus, setEditStatus] = useState<WorkerStatus>('active');
  const [editLinkedUserId, setEditLinkedUserId] = useState('');

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Queries
  const {
    data: workforceData,
    isLoading,
    isError,
    error: queryError,
  } = useQuery({
    queryKey: ['workforce', search, filterMineId, filterDeptId, filterShift, filterStatus],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (filterMineId) qs.set('mine_id', filterMineId);
      if (filterDeptId) qs.set('department_id', filterDeptId);
      if (filterShift) qs.set('shift', filterShift);
      if (filterStatus) qs.set('status', filterStatus);
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      return (await api.get<{ items: WorkerProfile[]; total: number }>(`/workforce${suffix}`)).data;
    },
  });

  // Unfiltered workforce list for accurate 1:1 user linking availability when managing workers
  const { data: allWorkersData } = useQuery({
    queryKey: ['workforce-link-index'],
    enabled: canManage && (showCreate || editingWorker !== null),
    queryFn: async () =>
      (await api.get<{ items: WorkerProfile[]; total: number }>('/workforce')).data,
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

  const { data: adminUsersData } = useQuery({
    queryKey: ['admin-users'],
    enabled: canReadAdminUsers && canManage,
    queryFn: async () =>
      (await api.get<{ items: AdminUser[]; total: number }>('/admin/users')).data,
  });

  const workers = useMemo(() => workforceData?.items ?? [], [workforceData?.items]);
  const adminUsers = useMemo(() => adminUsersData?.items ?? [], [adminUsersData?.items]);

  const userById = useMemo(
    () => new Map(adminUsers.map((u) => [u.id, u])),
    [adminUsers]
  );

  // Linked user IDs across all workers so already-linked accounts aren't double-assigned
  const linkedUserOwner = useMemo(() => {
    const map = new Map<string, string>();
    const source = allWorkersData?.items ?? workers;
    for (const w of source) {
      if (w.user_id) {
        map.set(w.user_id, w.id);
      }
    }
    return map;
  }, [allWorkersData, workers]);

  // Filter cascading options
  const filterDepts = useMemo(() => {
    const scopeMine = filterMineId || (!isSuperAdmin ? user?.mine_id || '' : '');
    if (!scopeMine) return departments;
    return departments.filter((d) => d.mine_id === scopeMine);
  }, [departments, filterMineId, isSuperAdmin, user?.mine_id]);

  // Create form cascading options
  const resolvedCreateMine = mineId || mines[0]?.id || '';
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
          (!deptId || !l.department_id || l.department_id === deptId)
      ),
    [locations, resolvedCreateMine, deptId]
  );
  const createEligibleUsers = useMemo(
    () =>
      adminUsers.filter(
        (u) =>
          u.status === 'active' &&
          (!u.mine_id || u.mine_id === resolvedCreateMine) &&
          !linkedUserOwner.has(u.id)
      ),
    [adminUsers, resolvedCreateMine, linkedUserOwner]
  );

  // Edit form cascading options
  const editDepts = useMemo(
    () => departments.filter((d) => d.mine_id === editMineId),
    [departments, editMineId]
  );
  const editLocations = useMemo(
    () =>
      locations.filter(
        (l) =>
          l.mine_id === editMineId &&
          (!editDeptId || !l.department_id || l.department_id === editDeptId)
      ),
    [locations, editMineId, editDeptId]
  );
  const editEligibleUsers = useMemo(
    () =>
      adminUsers.filter((u) => {
        if (u.mine_id && u.mine_id !== editMineId) return false;
        const ownerWorkerId = linkedUserOwner.get(u.id);
        return !ownerWorkerId || ownerWorkerId === editingWorker?.id;
      }),
    [adminUsers, editMineId, linkedUserOwner, editingWorker?.id]
  );

  // Summary metrics for current view
  const metrics = useMemo(() => {
    let active = 0;
    let portalLinked = 0;
    let trainingAlert = 0;
    for (const w of workers) {
      if (w.status === 'active') active += 1;
      if (w.user_id) portalLinked += 1;
      const t = getTrainingStatus(w.safety_training_valid_until);
      if (t.tone === 'expired' || t.tone === 'warn') trainingAlert += 1;
    }
    return { total: workers.length, active, portalLinked, trainingAlert };
  }, [workers]);

  // Mutations
  const createMut = useMutation({
    mutationFn: async () => {
      if (!resolvedCreateMine) {
        throw new Error('Create and select a mine in Administration first.');
      }
      return (
        await api.post<WorkerProfile>('/workforce', {
          employee_id: empId.trim(),
          full_name: fullName.trim(),
          designation: designation.trim(),
          shift,
          mine_id: resolvedCreateMine,
          department_id: deptId || null,
          location_id: locId || null,
          contact_number: contactNumber.trim() || null,
          emergency_contact: emergencyContact.trim() || null,
          safety_training_valid_until: trainingValidUntil || null,
          medical_fitness_status: medicalStatus,
          user_id: linkedUserId || null,
        })
      ).data;
    },
    onSuccess: (created) => {
      setShowCreate(false);
      setEmpId('');
      setFullName('');
      setDesignation('');
      setShift('day');
      setDeptId('');
      setLocId('');
      setContactNumber('');
      setEmergencyContact('');
      setTrainingValidUntil('');
      setMedicalStatus('fit');
      setLinkedUserId('');
      flashSuccess(`Worker profile '${created.employee_id} — ${created.full_name}' registered.`);
      void qc.invalidateQueries({ queryKey: ['workforce'] });
      void qc.invalidateQueries({ queryKey: ['workforce-link-index'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const updateMut = useMutation({
    mutationFn: async () => {
      if (!editingWorker) throw new Error('No worker selected.');
      return (
        await api.patch<WorkerProfile>(`/workforce/${editingWorker.id}`, {
          full_name: editFullName.trim(),
          designation: editDesignation.trim(),
          shift: editShift,
          mine_id: editMineId,
          department_id: editDeptId || null,
          location_id: editLocId || null,
          contact_number: editContactNumber.trim() || null,
          emergency_contact: editEmergencyContact.trim() || null,
          safety_training_valid_until: editTrainingValidUntil || null,
          medical_fitness_status: editMedicalStatus,
          status: editStatus,
          user_id: canReadAdminUsers ? editLinkedUserId || null : editingWorker.user_id || null,
        })
      ).data;
    },
    onSuccess: (updated) => {
      setEditingWorker(null);
      flashSuccess(`Worker profile '${updated.employee_id}' updated (status: ${updated.status}).`);
      void qc.invalidateQueries({ queryKey: ['workforce'] });
      void qc.invalidateQueries({ queryKey: ['workforce-link-index'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const openEdit = (w: WorkerProfile) => {
    setShowCreate(false);
    setError(null);
    setNotice(null);
    setEditingWorker(w);
    setEditFullName(w.full_name);
    setEditDesignation(w.designation);
    setEditShift((w.shift as ShiftType) || 'day');
    setEditMineId(w.mine_id);
    setEditDeptId(w.department_id || '');
    setEditLocId(w.location_id || '');
    setEditContactNumber(w.contact_number || '');
    setEditEmergencyContact(w.emergency_contact || '');
    setEditTrainingValidUntil(w.safety_training_valid_until || '');
    setEditMedicalStatus(
      (['fit', 'restricted', 'unfit', 'pending'].includes(w.medical_fitness_status)
        ? w.medical_fitness_status
        : 'pending') as MedicalStatus
    );
    setEditStatus(
      (['active', 'on_leave', 'inactive'].includes(w.status)
        ? w.status
        : 'active') as WorkerStatus
    );
    setEditLinkedUserId(w.user_id || '');
  };

  const hasActiveFilters = Boolean(
    search.trim() || filterMineId || filterDeptId || filterShift || filterStatus
  );

  const clearFilters = () => {
    setSearch('');
    setFilterMineId('');
    setFilterDeptId('');
    setFilterShift('');
    setFilterStatus('');
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Workforce & Safety Records"
        description="Employee directory, mine and department allocation, shift schedules, safety training validity, and access-controlled personnel records."
        actions={
          canManage && (
            <button
              type="button"
              onClick={() => {
                setEditingWorker(null);
                setError(null);
                setShowCreate((v) => !v);
              }}
              className="gov-btn-primary text-xs"
            >
              {showCreate ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
              {showCreate ? 'Close Form' : 'Register Worker Profile'}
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
          <button
            type="button"
            onClick={() => setError(null)}
            aria-label="Dismiss error"
            className="text-status-critical hover:underline"
          >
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
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss notice"
            className="text-status-compliant hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {isWorkerOnly && (
        <div className="flex items-start gap-2 rounded border border-blue-200 bg-status-info-bg p-3 text-xs text-status-info">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            Showing your linked personal workforce safety profile only. Contact your Mine Manager or
            Administrator for roster or medical record updates.
          </span>
        </div>
      )}

      {isRedactedPersonalView && (
        <div className="flex items-start gap-2 rounded border border-slate-300 bg-slate-50 p-3 text-xs text-slate-700">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-navy-800" aria-hidden="true" />
          <span>
            Personal contact details and medical fitness classifications are access-restricted for
            your role and hidden by server-side RBAC policy.
          </span>
        </div>
      )}

      {canManage && mines.length === 0 && (
        <div className="flex items-center justify-between gap-3 rounded border border-amber-300 bg-status-warning-bg p-3.5 text-xs text-status-warning">
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              No mine sites are configured yet. Create at least one mine and department before
              registering workforce personnel.
            </span>
          </div>
          {canConfigureMines && (
            <Link to="/admin" className="gov-btn-secondary shrink-0 text-xs">
              Open Administration
            </Link>
          )}
        </div>
      )}

      {/* Summary KPI Strip */}
      <section aria-label="Workforce summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Personnel in Scope
          </div>
          <div className="mt-1 flex items-center gap-2 text-2xl font-bold text-navy-950">
            <Users className="h-5 w-5 text-navy-800" aria-hidden="true" />
            <span>{metrics.total}</span>
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Active Roster
          </div>
          <div className="mt-1 text-2xl font-bold text-status-compliant">{metrics.active}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Portal-Linked Accounts
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-900">{metrics.portalLinked}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Training Due / Expired
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.trainingAlert > 0 ? 'text-status-warning' : 'text-slate-700'
            }`}
          >
            {metrics.trainingAlert}
          </div>
        </div>
      </section>

      {/* Register Worker Form */}
      {showCreate && canManage && (
        <section className="gov-card border-l-4 border-l-navy-900 p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-navy-950">Register Workforce Profile</h2>
              <p className="mt-0.5 text-xs text-slate-600">
                Workforce profiles track field safety, shift, training, and medical fitness records.
                Linking a portal user account is optional and managed separately in Administration.
              </p>
            </div>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              createMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div>
              <label htmlFor="w-emp" className="gov-label">
                Employee ID *
              </label>
              <input
                id="w-emp"
                required
                minLength={2}
                maxLength={50}
                value={empId}
                onChange={(e) => setEmpId(e.target.value)}
                placeholder="EMP-WRK-101"
                className="gov-input uppercase"
              />
            </div>

            <div>
              <label htmlFor="w-name" className="gov-label">
                Full Name *
              </label>
              <input
                id="w-name"
                required
                minLength={2}
                maxLength={150}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Rajesh Kumar Mahto"
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="w-desig" className="gov-label">
                Designation *
              </label>
              <input
                id="w-desig"
                required
                minLength={2}
                maxLength={100}
                value={designation}
                onChange={(e) => setDesignation(e.target.value)}
                placeholder="Longwall Operator / Ventilation Assistant"
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="w-mine" className="gov-label">
                Mine Site *
              </label>
              <select
                id="w-mine"
                required
                value={resolvedCreateMine}
                onChange={(e) => {
                  setMineId(e.target.value);
                  setDeptId('');
                  setLocId('');
                  setLinkedUserId('');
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
              <label htmlFor="w-dept" className="gov-label">
                Department
              </label>
              <select
                id="w-dept"
                value={deptId}
                onChange={(e) => {
                  setDeptId(e.target.value);
                  setLocId('');
                }}
                disabled={!resolvedCreateMine}
                className="gov-input"
              >
                <option value="">— Unassigned —</option>
                {createDepts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} — {d.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="w-loc" className="gov-label">
                Work Zone / Location
              </label>
              <select
                id="w-loc"
                value={locId}
                onChange={(e) => setLocId(e.target.value)}
                disabled={!resolvedCreateMine}
                className="gov-input"
              >
                <option value="">— Mine-Wide / Unassigned —</option>
                {createLocations.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="w-shift" className="gov-label">
                Shift *
              </label>
              <select
                id="w-shift"
                value={shift}
                onChange={(e) => setShift(e.target.value as ShiftType)}
                className="gov-input"
              >
                <option value="day">Day Shift</option>
                <option value="evening">Evening Shift</option>
                <option value="night">Night Shift</option>
              </select>
            </div>

            <div>
              <label htmlFor="w-medical" className="gov-label">
                Medical Fitness *
              </label>
              <select
                id="w-medical"
                value={medicalStatus}
                onChange={(e) => setMedicalStatus(e.target.value as MedicalStatus)}
                className="gov-input"
              >
                <option value="fit">Fit for Duty</option>
                <option value="restricted">Restricted Duty</option>
                <option value="pending">Medical Pending</option>
                <option value="unfit">Unfit for Duty</option>
              </select>
            </div>

            <div>
              <label htmlFor="w-training" className="gov-label">
                Safety Training Valid Until
              </label>
              <input
                id="w-training"
                type="date"
                value={trainingValidUntil}
                onChange={(e) => setTrainingValidUntil(e.target.value)}
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="w-contact" className="gov-label">
                Contact Number
              </label>
              <input
                id="w-contact"
                maxLength={30}
                value={contactNumber}
                onChange={(e) => setContactNumber(e.target.value)}
                placeholder="+91-98XXXXXXXX"
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="w-emergency" className="gov-label">
                Emergency Contact
              </label>
              <input
                id="w-emergency"
                maxLength={120}
                value={emergencyContact}
                onChange={(e) => setEmergencyContact(e.target.value)}
                placeholder="Name & phone number"
                className="gov-input"
              />
            </div>

            {canReadAdminUsers && (
              <div>
                <label htmlFor="w-user" className="gov-label">
                  Linked Portal Account (Optional)
                </label>
                <select
                  id="w-user"
                  value={linkedUserId}
                  onChange={(e) => setLinkedUserId(e.target.value)}
                  className="gov-input"
                >
                  <option value="">— No Portal Login Linked —</option>
                  {createEligibleUsers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name} ({u.email})
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="flex items-end justify-end gap-2 sm:col-span-2 lg:col-span-3">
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
                {createMut.isPending ? 'Saving...' : 'Save Worker Profile'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Edit Worker Panel */}
      {editingWorker && canManage && (
        <section className="gov-card border-l-4 border-l-industrial-orange p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-navy-950">
                Edit Worker Profile:{' '}
                <span className="font-mono text-navy-800">{editingWorker.employee_id}</span>
              </h2>
              <p className="mt-0.5 text-xs text-slate-600">
                All modifications are recorded in the immutable governance audit trail.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setEditingWorker(null)}
              aria-label="Close edit panel"
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" /> Close
            </button>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              updateMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div>
              <label htmlFor="ew-name" className="gov-label">
                Full Name *
              </label>
              <input
                id="ew-name"
                required
                minLength={2}
                maxLength={150}
                value={editFullName}
                onChange={(e) => setEditFullName(e.target.value)}
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="ew-desig" className="gov-label">
                Designation *
              </label>
              <input
                id="ew-desig"
                required
                minLength={2}
                maxLength={100}
                value={editDesignation}
                onChange={(e) => setEditDesignation(e.target.value)}
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="ew-status" className="gov-label">
                Employment Status *
              </label>
              <select
                id="ew-status"
                value={editStatus}
                onChange={(e) => setEditStatus(e.target.value as WorkerStatus)}
                className="gov-input"
              >
                <option value="active">Active</option>
                <option value="on_leave">On Leave</option>
                <option value="inactive">Inactive</option>
              </select>
            </div>

            <div>
              <label htmlFor="ew-mine" className="gov-label">
                Mine Site *
              </label>
              <select
                id="ew-mine"
                required
                value={editMineId}
                onChange={(e) => {
                  const nextMine = e.target.value;
                  setEditMineId(nextMine);
                  setEditDeptId('');
                  setEditLocId('');
                  const curLinked = userById.get(editLinkedUserId);
                  if (curLinked?.mine_id && curLinked.mine_id !== nextMine) {
                    setEditLinkedUserId('');
                  }
                }}
                className="gov-input"
              >
                {mines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.code} — {m.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="ew-dept" className="gov-label">
                Department
              </label>
              <select
                id="ew-dept"
                value={editDeptId}
                onChange={(e) => {
                  setEditDeptId(e.target.value);
                  setEditLocId('');
                }}
                className="gov-input"
              >
                <option value="">— Unassigned —</option>
                {editDepts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} — {d.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="ew-loc" className="gov-label">
                Work Zone / Location
              </label>
              <select
                id="ew-loc"
                value={editLocId}
                onChange={(e) => setEditLocId(e.target.value)}
                className="gov-input"
              >
                <option value="">— Mine-Wide / Unassigned —</option>
                {editLocations.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="ew-shift" className="gov-label">
                Shift *
              </label>
              <select
                id="ew-shift"
                value={editShift}
                onChange={(e) => setEditShift(e.target.value as ShiftType)}
                className="gov-input"
              >
                <option value="day">Day Shift</option>
                <option value="evening">Evening Shift</option>
                <option value="night">Night Shift</option>
              </select>
            </div>

            <div>
              <label htmlFor="ew-medical" className="gov-label">
                Medical Fitness *
              </label>
              <select
                id="ew-medical"
                value={editMedicalStatus}
                onChange={(e) => setEditMedicalStatus(e.target.value as MedicalStatus)}
                className="gov-input"
              >
                <option value="fit">Fit for Duty</option>
                <option value="restricted">Restricted Duty</option>
                <option value="pending">Medical Pending</option>
                <option value="unfit">Unfit for Duty</option>
              </select>
            </div>

            <div>
              <label htmlFor="ew-training" className="gov-label">
                Safety Training Valid Until
              </label>
              <input
                id="ew-training"
                type="date"
                value={editTrainingValidUntil}
                onChange={(e) => setEditTrainingValidUntil(e.target.value)}
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="ew-contact" className="gov-label">
                Contact Number
              </label>
              <input
                id="ew-contact"
                maxLength={30}
                value={editContactNumber}
                onChange={(e) => setEditContactNumber(e.target.value)}
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="ew-emergency" className="gov-label">
                Emergency Contact
              </label>
              <input
                id="ew-emergency"
                maxLength={120}
                value={editEmergencyContact}
                onChange={(e) => setEditEmergencyContact(e.target.value)}
                className="gov-input"
              />
            </div>

            {canReadAdminUsers && (
              <div>
                <label htmlFor="ew-user" className="gov-label">
                  Linked Portal Account (Optional)
                </label>
                <select
                  id="ew-user"
                  value={editLinkedUserId}
                  onChange={(e) => setEditLinkedUserId(e.target.value)}
                  className="gov-input"
                >
                  <option value="">— No Portal Login Linked —</option>
                  {editEligibleUsers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name} ({u.email})
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="flex items-end justify-end gap-2 sm:col-span-2 lg:col-span-3">
              <button
                type="button"
                onClick={() => setEditingWorker(null)}
                className="gov-btn-secondary"
              >
                Cancel
              </button>
              <button type="submit" disabled={updateMut.isPending} className="gov-btn-primary">
                {updateMut.isPending ? 'Updating...' : 'Update Worker Profile'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Search & Filter Bar */}
      {!isWorkerOnly && (
        <section aria-label="Filter workforce directory" className="gov-card p-3.5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
            <div className="relative lg:col-span-2">
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="text"
                aria-label="Search workforce"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search employee ID, name, or designation..."
                className="gov-input pl-9"
              />
            </div>

            {(isSuperAdmin || mines.length > 1) && (
              <div>
                <select
                  aria-label="Filter by mine"
                  value={filterMineId}
                  onChange={(e) => {
                    setFilterMineId(e.target.value);
                    setFilterDeptId('');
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
              </div>
            )}

            <div>
              <select
                aria-label="Filter by department"
                value={filterDeptId}
                onChange={(e) => setFilterDeptId(e.target.value)}
                className="gov-input"
              >
                <option value="">All Departments</option>
                {filterDepts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} — {d.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <select
                aria-label="Filter by shift"
                value={filterShift}
                onChange={(e) => setFilterShift(e.target.value)}
                className="gov-input"
              >
                <option value="">All Shifts</option>
                <option value="day">Day Shift</option>
                <option value="evening">Evening Shift</option>
                <option value="night">Night Shift</option>
              </select>
            </div>

            <div className="flex items-center gap-2">
              <select
                aria-label="Filter by status"
                value={filterStatus}
                onChange={(e) => setFilterStatus(e.target.value)}
                className="gov-input"
              >
                <option value="">All Statuses</option>
                <option value="active">Active</option>
                <option value="on_leave">On Leave</option>
                <option value="inactive">Inactive</option>
              </select>
              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={clearFilters}
                  className="gov-btn-secondary shrink-0 px-2.5 text-xs"
                  title="Clear all filters"
                >
                  Reset
                </button>
              )}
            </div>
          </div>
        </section>
      )}

      {/* Workforce Directory Table */}
      <section className="gov-card overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-navy-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5">Employee ID</th>
              <th className="px-3.5 py-2.5">Full Name & Contact</th>
              <th className="px-3.5 py-2.5">Designation</th>
              <th className="px-3.5 py-2.5">Mine / Department / Zone</th>
              <th className="px-3.5 py-2.5">Shift</th>
              <th className="px-3.5 py-2.5">Safety Training</th>
              <th className="px-3.5 py-2.5">Medical Fitness</th>
              <th className="px-3.5 py-2.5">Status</th>
              {canManage && <th className="px-3.5 py-2.5 text-right">Actions</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {isLoading ? (
              <tr>
                <td colSpan={canManage ? 9 : 8} className="px-4 py-8 text-center text-slate-500">
                  Loading workforce directory...
                </td>
              </tr>
            ) : isError ? (
              <tr>
                <td
                  colSpan={canManage ? 9 : 8}
                  className="px-4 py-8 text-center text-status-critical"
                >
                  Failed to load workforce records: {extractErrorMessage(queryError)}
                </td>
              </tr>
            ) : workers.length === 0 ? (
              <tr>
                <td colSpan={canManage ? 9 : 8} className="px-4 py-8 text-center text-slate-500">
                  {hasActiveFilters
                    ? 'No workforce records match the active filter criteria.'
                    : 'No workforce profiles registered in scope yet.'}
                </td>
              </tr>
            ) : (
              workers.map((w) => {
                const training = getTrainingStatus(w.safety_training_valid_until);
                const linkedAccount = w.user_id ? userById.get(w.user_id) : undefined;
                return (
                  <tr key={w.id} className="hover:bg-slate-50">
                    <td className="px-3.5 py-2.5 align-top">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono font-semibold text-navy-900">
                          {w.employee_id}
                        </span>
                        {w.is_demo && (
                          <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                            DEMO
                          </span>
                        )}
                      </div>
                      {w.user_id && (
                        <div
                          className="mt-1 inline-flex items-center gap-1 rounded bg-navy-50 px-1.5 py-0.5 text-[10px] font-medium text-navy-800"
                          title={
                            linkedAccount
                              ? `Linked to ${linkedAccount.email}`
                              : 'Linked to a MineGuard portal account'
                          }
                        >
                          <Link2 className="h-3 w-3" aria-hidden="true" />
                          <span>{linkedAccount ? linkedAccount.email : 'Portal Linked'}</span>
                        </div>
                      )}
                    </td>

                    <td className="px-3.5 py-2.5 align-top">
                      <div className="font-medium text-slate-900">{w.full_name}</div>
                      {w.contact_number && (
                        <div className="mt-0.5 text-[11px] text-slate-600">{w.contact_number}</div>
                      )}
                      {w.emergency_contact && (
                        <div className="text-[11px] text-slate-500">
                          ICE: {w.emergency_contact}
                        </div>
                      )}
                    </td>

                    <td className="px-3.5 py-2.5 align-top text-slate-800">{w.designation}</td>

                    <td className="px-3.5 py-2.5 align-top">
                      <div className="font-medium text-slate-900">{w.mine_name || '—'}</div>
                      <div className="text-[11px] text-slate-600">
                        {w.department_name || 'No department'}
                        {w.location_name ? ` · ${w.location_name}` : ''}
                      </div>
                    </td>

                    <td className="px-3.5 py-2.5 align-top capitalize text-slate-800">{w.shift}</td>

                    <td className="px-3.5 py-2.5 align-top">
                      <span
                        className={
                          training.tone === 'expired'
                            ? 'font-semibold text-status-critical'
                            : training.tone === 'warn'
                              ? 'font-semibold text-status-warning'
                              : training.tone === 'ok'
                                ? 'text-slate-800'
                                : 'text-slate-400'
                        }
                      >
                        {training.label}
                      </span>
                    </td>

                    <td className="px-3.5 py-2.5 align-top">
                      <StatusBadge value={w.medical_fitness_status} />
                    </td>

                    <td className="px-3.5 py-2.5 align-top">
                      <StatusBadge value={w.status} />
                    </td>

                    {canManage && (
                      <td className="px-3.5 py-2.5 align-top text-right">
                        <button
                          type="button"
                          onClick={() => openEdit(w)}
                          className="gov-btn-secondary px-2.5 py-1 text-xs"
                        >
                          <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                          Edit
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
