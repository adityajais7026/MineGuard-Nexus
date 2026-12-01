import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  Building2,
  CheckCircle2,
  Edit3,
  Layers,
  MapPin,
  Plus,
  Settings,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import {
  ROLE_LABELS,
  type AdminUser,
  type Department,
  type Mine,
  type MineLocation,
  type PermissionItem,
  type RoleDetail,
  type SystemSettingItem,
} from '@/types';

type AdminTab = 'mines' | 'departments' | 'locations' | 'users' | 'rbac' | 'settings';

const ALL_ROLE_CODES = [
  'super_admin',
  'mine_manager',
  'safety_officer',
  'environmental_officer',
  'compliance_officer',
  'site_supervisor',
  'worker',
] as const;

export function AdminPage() {
  const qc = useQueryClient();
  const [activeTab, setActiveTab] = useState<AdminTab>('mines');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Shared Queries
  const { data: mines = [], isLoading: loadingMines } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
  });

  const { data: departments = [], isLoading: loadingDepts } = useQuery({
    queryKey: ['admin-departments'],
    queryFn: async () => (await api.get<Department[]>('/admin/departments')).data,
  });

  const { data: locations = [], isLoading: loadingLocs } = useQuery({
    queryKey: ['admin-locations'],
    queryFn: async () => (await api.get<MineLocation[]>('/admin/locations')).data,
  });

  const { data: usersData, isLoading: loadingUsers } = useQuery({
    queryKey: ['admin-users'],
    queryFn: async () => (await api.get<{ items: AdminUser[]; total: number }>('/admin/users')).data,
  });

  const { data: rbacData, isLoading: loadingRbac } = useQuery({
    queryKey: ['admin-roles'],
    queryFn: async () =>
      (await api.get<{ roles: RoleDetail[]; permissions: PermissionItem[] }>('/admin/roles')).data,
  });

  const { data: settings = [], isLoading: loadingSettings } = useQuery({
    queryKey: ['admin-settings'],
    queryFn: async () => (await api.get<SystemSettingItem[]>('/admin/settings')).data,
  });

  const mineById = useMemo(() => new Map(mines.map((m) => [m.id, m])), [mines]);
  const deptById = useMemo(() => new Map(departments.map((d) => [d.id, d])), [departments]);

  // --- TAB 1: MINE STATE ---
  const [mineCode, setMineCode] = useState('');
  const [mineName, setMineName] = useState('');
  const [mineType, setMineType] = useState<'underground' | 'opencast' | 'mixed'>('underground');
  const [mineState, setMineState] = useState('');
  const [mineDistrict, setMineDistrict] = useState('');
  const [mineLicense, setMineLicense] = useState('');
  const [editingMine, setEditingMine] = useState<Mine | null>(null);
  const [editMineName, setEditMineName] = useState('');
  const [editMineType, setEditMineType] = useState<'underground' | 'opencast' | 'mixed'>('underground');
  const [editMineState, setEditMineState] = useState('');
  const [editMineDistrict, setEditMineDistrict] = useState('');
  const [editMineLicense, setEditMineLicense] = useState('');
  const [editMineStatus, setEditMineStatus] = useState<'active' | 'inactive' | 'suspended'>('active');

  const createMineMut = useMutation({
    mutationFn: async () =>
      (
        await api.post<Mine>('/admin/mines', {
          code: mineCode.trim(),
          name: mineName.trim(),
          mine_type: mineType,
          state: mineState.trim(),
          district: mineDistrict.trim(),
          license_number: mineLicense.trim() || null,
        })
      ).data,
    onSuccess: (created) => {
      setMineCode('');
      setMineName('');
      setMineState('');
      setMineDistrict('');
      setMineLicense('');
      flashSuccess(`Mine '${created.code} — ${created.name}' created.`);
      void qc.invalidateQueries({ queryKey: ['mines-list'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  const updateMineMut = useMutation({
    mutationFn: async (payload: {
      id: string;
      name?: string;
      mine_type?: string;
      state?: string;
      district?: string;
      license_number?: string;
      status?: string;
    }) => {
      const { id, ...body } = payload;
      return (await api.patch<Mine>(`/admin/mines/${id}`, body)).data;
    },
    onSuccess: (updated) => {
      setEditingMine(null);
      flashSuccess(`Mine '${updated.code}' updated (status: ${updated.status}).`);
      void qc.invalidateQueries({ queryKey: ['mines-list'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  // --- TAB 2: DEPARTMENT STATE ---
  const [deptFilterMine, setDeptFilterMine] = useState('');
  const [deptMineId, setDeptMineId] = useState('');
  const [deptCode, setDeptCode] = useState('');
  const [deptName, setDeptName] = useState('');
  const [deptDesc, setDeptDesc] = useState('');
  const [editingDept, setEditingDept] = useState<Department | null>(null);
  const [editDeptCode, setEditDeptCode] = useState('');
  const [editDeptName, setEditDeptName] = useState('');
  const [editDeptDesc, setEditDeptDesc] = useState('');

  const createDeptMut = useMutation({
    mutationFn: async () => {
      const targetMine = deptMineId || mines[0]?.id;
      if (!targetMine) throw new Error('Create and select a mine first.');
      return (
        await api.post<Department>('/admin/departments', {
          mine_id: targetMine,
          code: deptCode.trim(),
          name: deptName.trim(),
          description: deptDesc.trim() || null,
        })
      ).data;
    },
    onSuccess: (created) => {
      setDeptCode('');
      setDeptName('');
      setDeptDesc('');
      flashSuccess(`Department '${created.code} — ${created.name}' created.`);
      void qc.invalidateQueries({ queryKey: ['admin-departments'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  const updateDeptMut = useMutation({
    mutationFn: async (payload: {
      id: string;
      code?: string;
      name?: string;
      description?: string;
      is_active?: boolean;
    }) => {
      const { id, ...body } = payload;
      return (await api.patch<Department>(`/admin/departments/${id}`, body)).data;
    },
    onSuccess: (updated) => {
      setEditingDept(null);
      flashSuccess(`Department '${updated.code}' updated.`);
      void qc.invalidateQueries({ queryKey: ['admin-departments'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  // --- TAB 3: LOCATION STATE ---
  const [locFilterMine, setLocFilterMine] = useState('');
  const [locMineId, setLocMineId] = useState('');
  const [locDeptId, setLocDeptId] = useState('');
  const [locCode, setLocCode] = useState('');
  const [locName, setLocName] = useState('');
  const [locZoneType, setLocZoneType] = useState('extraction');
  const [locDepth, setLocDepth] = useState('');
  const [locRisk, setLocRisk] = useState<'low' | 'medium' | 'high' | 'critical'>('medium');
  const [editingLoc, setEditingLoc] = useState<MineLocation | null>(null);
  const [editLocCode, setEditLocCode] = useState('');
  const [editLocName, setEditLocName] = useState('');
  const [editLocDeptId, setEditLocDeptId] = useState('');
  const [editLocZoneType, setEditLocZoneType] = useState('extraction');
  const [editLocDepth, setEditLocDepth] = useState('');
  const [editLocRisk, setEditLocRisk] = useState<'low' | 'medium' | 'high' | 'critical'>('medium');

  const resolvedLocMine = locMineId || mines[0]?.id || '';
  const locDeptsForMine = useMemo(
    () => departments.filter((d) => d.mine_id === resolvedLocMine),
    [departments, resolvedLocMine]
  );

  const createLocMut = useMutation({
    mutationFn: async () => {
      if (!resolvedLocMine) throw new Error('Create and select a mine first.');
      return (
        await api.post<MineLocation>('/admin/locations', {
          mine_id: resolvedLocMine,
          department_id: locDeptId || null,
          code: locCode.trim(),
          name: locName.trim(),
          zone_type: locZoneType,
          depth_level_m: locDepth.trim() ? Number(locDepth) : null,
          risk_classification: locRisk,
        })
      ).data;
    },
    onSuccess: (created) => {
      setLocCode('');
      setLocName('');
      setLocDepth('');
      flashSuccess(`Mine location '${created.code} — ${created.name}' created.`);
      void qc.invalidateQueries({ queryKey: ['admin-locations'] });
      void qc.invalidateQueries({ queryKey: ['locations-list'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  const updateLocMut = useMutation({
    mutationFn: async (payload: {
      id: string;
      code?: string;
      name?: string;
      department_id?: string;
      zone_type?: string;
      depth_level_m?: number;
      risk_classification?: string;
      is_active?: boolean;
    }) => {
      const { id, ...body } = payload;
      return (await api.patch<MineLocation>(`/admin/locations/${id}`, body)).data;
    },
    onSuccess: (updated) => {
      setEditingLoc(null);
      flashSuccess(`Mine location '${updated.code}' updated.`);
      void qc.invalidateQueries({ queryKey: ['admin-locations'] });
      void qc.invalidateQueries({ queryKey: ['locations-list'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  // --- TAB 4: USERS & ROLES STATE ---
  const [uEmail, setUEmail] = useState('');
  const [uFullName, setUFullName] = useState('');
  const [uPhone, setUPhone] = useState('');
  const [uEmpCode, setUEmpCode] = useState('');
  const [uPassword, setUPassword] = useState('');
  const [uRoles, setURoles] = useState<string[]>(['safety_officer']);
  const [uMineId, setUMineId] = useState('');
  const [uDeptId, setUDeptId] = useState('');
  const [uLocId, setULocId] = useState('');

  const [editingUser, setEditingUser] = useState<AdminUser | null>(null);
  const [editUserName, setEditUserName] = useState('');
  const [editUserEmpCode, setEditUserEmpCode] = useState('');
  const [editUserStatus, setEditUserStatus] = useState<'active' | 'suspended' | 'inactive'>('active');
  const [editUserMineId, setEditUserMineId] = useState('');
  const [editUserDeptId, setEditUserDeptId] = useState('');
  const [editUserLocId, setEditUserLocId] = useState('');
  const [editUserRoles, setEditUserRoles] = useState<string[]>([]);

  const isCreatingSuperAdmin = uRoles.includes('super_admin');
  const resolvedUserMine = isCreatingSuperAdmin ? uMineId : uMineId || mines[0]?.id || '';
  const userDeptsForMine = useMemo(
    () => departments.filter((d) => d.mine_id === resolvedUserMine && d.is_active),
    [departments, resolvedUserMine]
  );
  const userLocsForMine = useMemo(
    () => locations.filter((l) => l.mine_id === resolvedUserMine && l.is_active),
    [locations, resolvedUserMine]
  );

  const editUserDepts = useMemo(
    () => departments.filter((d) => d.mine_id === editUserMineId),
    [departments, editUserMineId]
  );
  const editUserLocs = useMemo(
    () => locations.filter((l) => l.mine_id === editUserMineId),
    [locations, editUserMineId]
  );

  const toggleRoleIn = (list: string[], code: string, setter: (v: string[]) => void) => {
    if (list.includes(code)) {
      setter(list.filter((r) => r !== code));
    } else {
      setter([...list, code]);
    }
  };

  const createUserMut = useMutation({
    mutationFn: async () => {
      if (uRoles.length === 0) throw new Error('Select at least one role.');
      if (!isCreatingSuperAdmin && (!resolvedUserMine || !uDeptId)) {
        throw new Error('Operational roles must be assigned to both a mine and a department.');
      }
      return (
        await api.post<AdminUser>('/admin/users', {
          email: uEmail.trim(),
          password: uPassword,
          full_name: uFullName.trim(),
          phone: uPhone.trim() || null,
          employee_code: uEmpCode.trim() || null,
          mine_id: resolvedUserMine || null,
          department_id: uDeptId || null,
          assigned_location_id: uLocId || null,
          role_codes: uRoles,
        })
      ).data;
    },
    onSuccess: (created) => {
      setUEmail('');
      setUFullName('');
      setUPhone('');
      setUEmpCode('');
      setUPassword('');
      setULocId('');
      flashSuccess(`Account created for ${created.full_name} (${created.email}).`);
      void qc.invalidateQueries({ queryKey: ['admin-users'] });
      void qc.invalidateQueries({ queryKey: ['assignable-users'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  const updateUserMut = useMutation({
    mutationFn: async () => {
      if (!editingUser) return;
      if (editUserRoles.length === 0) throw new Error('User must have at least one assigned role.');
      const isEditingSuper = editUserRoles.includes('super_admin');
      if (!isEditingSuper && (!editUserMineId || !editUserDeptId)) {
        throw new Error('Operational roles require both a mine and a department.');
      }
      return (
        await api.patch<AdminUser>(`/admin/users/${editingUser.id}`, {
          full_name: editUserName.trim(),
          employee_code: editUserEmpCode.trim() || undefined,
          status: editUserStatus,
          mine_id: editUserMineId || undefined,
          department_id: editUserDeptId || undefined,
          assigned_location_id: editUserLocId || undefined,
          role_codes: editUserRoles,
        })
      ).data;
    },
    onSuccess: (updated) => {
      if (updated) {
        flashSuccess(`User '${updated.email}' updated.`);
      }
      setEditingUser(null);
      void qc.invalidateQueries({ queryKey: ['admin-users'] });
      void qc.invalidateQueries({ queryKey: ['assignable-users'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  // --- TAB 6: SYSTEM SETTINGS STATE ---
  const [setKey, setSetKey] = useState('');
  const [setDesc, setSetDesc] = useState('');
  const [setJson, setSetJson] = useState('{\n  \n}');

  const upsertSettingMut = useMutation({
    mutationFn: async () => {
      let parsed: Record<string, unknown>;
      try {
        parsed = JSON.parse(setJson);
        if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
          throw new Error('Value must be a JSON object.');
        }
      } catch (e) {
        throw new Error(e instanceof Error ? `Invalid JSON object: ${e.message}` : 'Invalid JSON object.');
      }
      const key = setKey.trim();
      if (!key) throw new Error('Setting key is required.');
      return (
        await api.put(`/admin/settings/${encodeURIComponent(key)}`, {
          value_json: parsed,
          description: setDesc.trim() || null,
        })
      ).data;
    },
    onSuccess: () => {
      flashSuccess(`System setting '${setKey.trim()}' saved.`);
      setSetKey('');
      setSetDesc('');
      setSetJson('{\n  \n}');
      void qc.invalidateQueries({ queryKey: ['admin-settings'] });
    },
    onError: (err) => setError(extractErrorMessage(err)),
  });

  const filteredDepartments = useMemo(
    () => (deptFilterMine ? departments.filter((d) => d.mine_id === deptFilterMine) : departments),
    [departments, deptFilterMine]
  );

  const filteredLocations = useMemo(
    () => (locFilterMine ? locations.filter((l) => l.mine_id === locFilterMine) : locations),
    [locations, locFilterMine]
  );

  const tabs: Array<{ id: AdminTab; label: string; icon: typeof Building2; count?: number }> = [
    { id: 'mines', label: 'Mines', icon: Building2, count: mines.length },
    { id: 'departments', label: 'Departments', icon: Layers, count: departments.length },
    { id: 'locations', label: 'Locations & Zones', icon: MapPin, count: locations.length },
    { id: 'users', label: 'Users & Roles', icon: Users, count: usersData?.total },
    { id: 'rbac', label: 'RBAC Matrix', icon: ShieldCheck, count: rbacData?.roles.length },
    { id: 'settings', label: 'System Config', icon: Settings, count: settings.length },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="System Administration & Mine Configuration"
        description="Configure operational mines, departments, underground/surface zones, user role assignments, and platform governance settings. All changes are logged to the immutable audit trail."
      />

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div role="status" className="flex items-start gap-2 rounded border border-emerald-300 bg-status-compliant-bg p-3 text-xs text-status-compliant">
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{notice}</span>
        </div>
      )}

      {/* Navigation Tabs */}
      <div role="tablist" aria-label="Administration sections" className="flex flex-wrap gap-2 border-b border-surface-border pb-3">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => {
                setActiveTab(tab.id);
                setError(null);
                setNotice(null);
              }}
              className={`inline-flex items-center gap-2 rounded px-3.5 py-2 text-xs font-semibold transition-colors ${
                active
                  ? 'bg-navy-900 text-white'
                  : 'border border-surface-border bg-white text-slate-700 hover:bg-slate-50'
              }`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{tab.label}</span>
              {typeof tab.count === 'number' && (
                <span className={`rounded px-1.5 py-0.5 text-[10px] ${active ? 'bg-navy-700 text-white' : 'bg-navy-50 text-navy-900'}`}>
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* TAB 1: MINES */}
      {activeTab === 'mines' && (
        <div className="space-y-5">
          <section className="gov-card p-5 border-l-4 border-l-navy-900">
            <h2 className="text-sm font-bold text-navy-950 flex items-center gap-2">
              <Plus className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
              Register Coal Mine Site
            </h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createMineMut.mutate();
              }}
              className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3"
            >
              <div>
                <label htmlFor="m-code" className="gov-label">Mine Code *</label>
                <input id="m-code" required minLength={2} value={mineCode} onChange={(e) => setMineCode(e.target.value)} placeholder="e.g. JH-UG-01" className="gov-input" />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="m-name" className="gov-label">Mine Name *</label>
                <input id="m-name" required minLength={2} value={mineName} onChange={(e) => setMineName(e.target.value)} placeholder="e.g. Jharia Sector IV Underground Colliery" className="gov-input" />
              </div>
              <div>
                <label htmlFor="m-type" className="gov-label">Mine Type *</label>
                <select id="m-type" value={mineType} onChange={(e) => setMineType(e.target.value as 'underground' | 'opencast' | 'mixed')} className="gov-input">
                  <option value="underground">Underground</option>
                  <option value="opencast">Opencast</option>
                  <option value="mixed">Mixed</option>
                </select>
              </div>
              <div>
                <label htmlFor="m-state" className="gov-label">State *</label>
                <input id="m-state" required minLength={2} value={mineState} onChange={(e) => setMineState(e.target.value)} placeholder="e.g. Jharkhand" className="gov-input" />
              </div>
              <div>
                <label htmlFor="m-dist" className="gov-label">District *</label>
                <input id="m-dist" required minLength={2} value={mineDistrict} onChange={(e) => setMineDistrict(e.target.value)} placeholder="e.g. Dhanbad" className="gov-input" />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="m-lic" className="gov-label">DGMS / Mining Lease License (Optional)</label>
                <input id="m-lic" value={mineLicense} onChange={(e) => setMineLicense(e.target.value)} placeholder="e.g. CIL-JH-2026-004" className="gov-input" />
              </div>
              <div className="flex items-end justify-end">
                <button type="submit" disabled={createMineMut.isPending} className="gov-btn-primary w-full sm:w-auto">
                  {createMineMut.isPending ? 'Creating...' : 'Create Mine'}
                </button>
              </div>
            </form>
          </section>

          {editingMine && (
            <section className="gov-card p-5 border-t-4 border-t-industrial-orange">
              <div className="flex items-center justify-between border-b border-surface-border pb-2.5">
                <h3 className="text-sm font-bold text-navy-950">Edit Mine: {editingMine.code}</h3>
                <button type="button" onClick={() => setEditingMine(null)} className="gov-btn-secondary text-xs">Cancel</button>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  updateMineMut.mutate({
                    id: editingMine.id,
                    name: editMineName,
                    mine_type: editMineType,
                    state: editMineState,
                    district: editMineDistrict,
                    license_number: editMineLicense,
                    status: editMineStatus,
                  });
                }}
                className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3"
              >
                <div className="sm:col-span-2">
                  <label htmlFor="em-name" className="gov-label">Mine Name *</label>
                  <input id="em-name" required value={editMineName} onChange={(e) => setEditMineName(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="em-status" className="gov-label">Operational Status</label>
                  <select id="em-status" value={editMineStatus} onChange={(e) => setEditMineStatus(e.target.value as 'active' | 'inactive' | 'suspended')} className="gov-input">
                    <option value="active">Active</option>
                    <option value="inactive">Inactive</option>
                    <option value="suspended">Suspended</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="em-type" className="gov-label">Mine Type</label>
                  <select id="em-type" value={editMineType} onChange={(e) => setEditMineType(e.target.value as 'underground' | 'opencast' | 'mixed')} className="gov-input">
                    <option value="underground">Underground</option>
                    <option value="opencast">Opencast</option>
                    <option value="mixed">Mixed</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="em-state" className="gov-label">State</label>
                  <input id="em-state" required value={editMineState} onChange={(e) => setEditMineState(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="em-dist" className="gov-label">District</label>
                  <input id="em-dist" required value={editMineDistrict} onChange={(e) => setEditMineDistrict(e.target.value)} className="gov-input" />
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="em-lic" className="gov-label">License Number</label>
                  <input id="em-lic" value={editMineLicense} onChange={(e) => setEditMineLicense(e.target.value)} className="gov-input" />
                </div>
                <div className="flex items-end justify-end">
                  <button type="submit" disabled={updateMineMut.isPending} className="gov-btn-accent w-full sm:w-auto">
                    {updateMineMut.isPending ? 'Saving...' : 'Save Mine Changes'}
                  </button>
                </div>
              </form>
            </section>
          )}

          <section className="gov-card overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-navy-50 text-slate-700 uppercase border-b border-surface-border">
                <tr>
                  <th className="px-3.5 py-2.5">Code</th>
                  <th className="px-3.5 py-2.5">Mine Name</th>
                  <th className="px-3.5 py-2.5">Type</th>
                  <th className="px-3.5 py-2.5">Location</th>
                  <th className="px-3.5 py-2.5">License</th>
                  <th className="px-3.5 py-2.5">Status</th>
                  <th className="px-3.5 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border">
                {loadingMines ? (
                  <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">Loading mines...</td></tr>
                ) : mines.length === 0 ? (
                  <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">No mines configured yet. Register your first mine above.</td></tr>
                ) : (
                  mines.map((m) => (
                    <tr key={m.id} className="hover:bg-slate-50">
                      <td className="px-3.5 py-2.5 font-semibold text-navy-900 whitespace-nowrap">
                        {m.code}
                        {m.is_demo && (
                          <span className="ml-1.5 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                            DEMO
                          </span>
                        )}
                      </td>
                      <td className="px-3.5 py-2.5 font-medium text-slate-900">{m.name}</td>
                      <td className="px-3.5 py-2.5 capitalize">{m.mine_type}</td>
                      <td className="px-3.5 py-2.5">{m.district}, {m.state}</td>
                      <td className="px-3.5 py-2.5 text-slate-600">{m.license_number || '—'}</td>
                      <td className="px-3.5 py-2.5"><StatusBadge value={m.status} /></td>
                      <td className="px-3.5 py-2.5 text-right space-x-1.5 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingMine(m);
                            setEditMineName(m.name);
                            setEditMineType(m.mine_type as 'underground' | 'opencast' | 'mixed');
                            setEditMineState(m.state);
                            setEditMineDistrict(m.district);
                            setEditMineLicense(m.license_number || '');
                            setEditMineStatus(m.status as 'active' | 'inactive' | 'suspended');
                          }}
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          <Edit3 className="h-3 w-3" /> Edit
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            updateMineMut.mutate({
                              id: m.id,
                              status: m.status === 'active' ? 'inactive' : 'active',
                            })
                          }
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          {m.status === 'active' ? 'Deactivate' : 'Activate'}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>
        </div>
      )}

      {/* TAB 2: DEPARTMENTS */}
      {activeTab === 'departments' && (
        <div className="space-y-5">
          <section className="gov-card p-5 border-l-4 border-l-navy-900">
            <h2 className="text-sm font-bold text-navy-950 flex items-center gap-2">
              <Plus className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
              Create Mine Department
            </h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createDeptMut.mutate();
              }}
              className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-4"
            >
              <div>
                <label htmlFor="d-mine" className="gov-label">Mine Site *</label>
                <select id="d-mine" required value={deptMineId || mines[0]?.id || ''} onChange={(e) => setDeptMineId(e.target.value)} className="gov-input">
                  {mines.length === 0 && <option value="">No mines configured</option>}
                  {mines.map((m) => (
                    <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="d-code" className="gov-label">Department Code *</label>
                <input id="d-code" required minLength={2} value={deptCode} onChange={(e) => setDeptCode(e.target.value)} placeholder="e.g. SAFETY" className="gov-input" />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="d-name" className="gov-label">Department Name *</label>
                <input id="d-name" required minLength={2} value={deptName} onChange={(e) => setDeptName(e.target.value)} placeholder="e.g. Safety & Rescue Department" className="gov-input" />
              </div>
              <div className="sm:col-span-3">
                <label htmlFor="d-desc" className="gov-label">Scope / Description</label>
                <input id="d-desc" value={deptDesc} onChange={(e) => setDeptDesc(e.target.value)} placeholder="Operational responsibilities..." className="gov-input" />
              </div>
              <div className="flex items-end justify-end">
                <button type="submit" disabled={createDeptMut.isPending || mines.length === 0} className="gov-btn-primary w-full sm:w-auto">
                  {createDeptMut.isPending ? 'Saving...' : 'Create Department'}
                </button>
              </div>
            </form>
          </section>

          {editingDept && (
            <section className="gov-card p-5 border-t-4 border-t-industrial-orange">
              <div className="flex items-center justify-between border-b border-surface-border pb-2.5">
                <h3 className="text-sm font-bold text-navy-950">Edit Department: {editingDept.code}</h3>
                <button type="button" onClick={() => setEditingDept(null)} className="gov-btn-secondary text-xs">Cancel</button>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  updateDeptMut.mutate({
                    id: editingDept.id,
                    code: editDeptCode,
                    name: editDeptName,
                    description: editDeptDesc,
                  });
                }}
                className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-4"
              >
                <div>
                  <label htmlFor="ed-code" className="gov-label">Code *</label>
                  <input id="ed-code" required value={editDeptCode} onChange={(e) => setEditDeptCode(e.target.value)} className="gov-input" />
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="ed-name" className="gov-label">Department Name *</label>
                  <input id="ed-name" required value={editDeptName} onChange={(e) => setEditDeptName(e.target.value)} className="gov-input" />
                </div>
                <div className="sm:col-span-3">
                  <label htmlFor="ed-desc" className="gov-label">Description</label>
                  <input id="ed-desc" value={editDeptDesc} onChange={(e) => setEditDeptDesc(e.target.value)} className="gov-input" />
                </div>
                <div className="flex items-end justify-end">
                  <button type="submit" disabled={updateDeptMut.isPending} className="gov-btn-accent w-full sm:w-auto">
                    Save Changes
                  </button>
                </div>
              </form>
            </section>
          )}

          <div className="gov-card p-3 flex items-center gap-3">
            <label htmlFor="filter-dept-mine" className="text-xs font-semibold text-slate-700">Filter by Mine:</label>
            <select id="filter-dept-mine" value={deptFilterMine} onChange={(e) => setDeptFilterMine(e.target.value)} className="gov-input w-auto min-w-[220px]">
              <option value="">All Configured Mines</option>
              {mines.map((m) => (
                <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
              ))}
            </select>
          </div>

          <section className="gov-card overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-navy-50 text-slate-700 uppercase border-b border-surface-border">
                <tr>
                  <th className="px-3.5 py-2.5">Mine</th>
                  <th className="px-3.5 py-2.5">Code</th>
                  <th className="px-3.5 py-2.5">Department Name</th>
                  <th className="px-3.5 py-2.5">Description</th>
                  <th className="px-3.5 py-2.5">Status</th>
                  <th className="px-3.5 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border">
                {loadingDepts ? (
                  <tr><td colSpan={6} className="px-4 py-6 text-center text-slate-500">Loading departments...</td></tr>
                ) : filteredDepartments.length === 0 ? (
                  <tr><td colSpan={6} className="px-4 py-6 text-center text-slate-500">No departments found.</td></tr>
                ) : (
                  filteredDepartments.map((d) => (
                    <tr key={d.id} className="hover:bg-slate-50">
                      <td className="px-3.5 py-2.5 text-slate-600">{mineById.get(d.mine_id)?.code || d.mine_id}</td>
                      <td className="px-3.5 py-2.5 font-semibold text-navy-900">{d.code}</td>
                      <td className="px-3.5 py-2.5 font-medium text-slate-900">{d.name}</td>
                      <td className="px-3.5 py-2.5 text-slate-600">{d.description || '—'}</td>
                      <td className="px-3.5 py-2.5"><StatusBadge value={d.is_active ? 'active' : 'inactive'} /></td>
                      <td className="px-3.5 py-2.5 text-right space-x-1.5 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingDept(d);
                            setEditDeptCode(d.code);
                            setEditDeptName(d.name);
                            setEditDeptDesc(d.description || '');
                          }}
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          <Edit3 className="h-3 w-3" /> Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => updateDeptMut.mutate({ id: d.id, is_active: !d.is_active })}
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          {d.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>
        </div>
      )}

      {/* TAB 3: LOCATIONS & ZONES */}
      {activeTab === 'locations' && (
        <div className="space-y-5">
          <section className="gov-card p-5 border-l-4 border-l-navy-900">
            <h2 className="text-sm font-bold text-navy-950 flex items-center gap-2">
              <Plus className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
              Register Mine Location / Operational Zone
            </h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createLocMut.mutate();
              }}
              className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3"
            >
              <div>
                <label htmlFor="l-mine" className="gov-label">Mine Site *</label>
                <select
                  id="l-mine"
                  required
                  value={resolvedLocMine}
                  onChange={(e) => {
                    setLocMineId(e.target.value);
                    setLocDeptId('');
                  }}
                  className="gov-input"
                >
                  {mines.length === 0 && <option value="">No mines configured</option>}
                  {mines.map((m) => (
                    <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="l-dept" className="gov-label">Responsible Department</label>
                <select id="l-dept" value={locDeptId} onChange={(e) => setLocDeptId(e.target.value)} className="gov-input">
                  <option value="">Unassigned / Shared Zone</option>
                  {locDeptsForMine.map((d) => (
                    <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="l-code" className="gov-label">Location Code *</label>
                <input id="l-code" required minLength={2} value={locCode} onChange={(e) => setLocCode(e.target.value)} placeholder="e.g. UG-SEC-A" className="gov-input" />
              </div>
              <div>
                <label htmlFor="l-name" className="gov-label">Zone Name *</label>
                <input id="l-name" required minLength={2} value={locName} onChange={(e) => setLocName(e.target.value)} placeholder="e.g. Underground Section A" className="gov-input" />
              </div>
              <div>
                <label htmlFor="l-ztype" className="gov-label">Zone Classification</label>
                <select id="l-ztype" value={locZoneType} onChange={(e) => setLocZoneType(e.target.value)} className="gov-input">
                  <option value="extraction">Extraction / Coal Face</option>
                  <option value="haulage">Haulage / Conveyor</option>
                  <option value="ventilation">Ventilation / Return Airway</option>
                  <option value="maintenance">Equipment Maintenance</option>
                  <option value="surface">Surface Operations</option>
                  <option value="entrance">Main Entrance / Shaft Portal</option>
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="l-depth" className="gov-label">Depth (m)</label>
                  <input id="l-depth" type="number" value={locDepth} onChange={(e) => setLocDepth(e.target.value)} placeholder="e.g. 220" className="gov-input" />
                </div>
                <div>
                  <label htmlFor="l-risk" className="gov-label">Risk Level</label>
                  <select id="l-risk" value={locRisk} onChange={(e) => setLocRisk(e.target.value as 'low' | 'medium' | 'high' | 'critical')} className="gov-input">
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                    <option value="critical">Critical</option>
                  </select>
                </div>
              </div>
              <div className="sm:col-span-3 flex justify-end">
                <button type="submit" disabled={createLocMut.isPending || mines.length === 0} className="gov-btn-primary">
                  {createLocMut.isPending ? 'Saving...' : 'Create Mine Location'}
                </button>
              </div>
            </form>
          </section>

          {editingLoc && (
            <section className="gov-card p-5 border-t-4 border-t-industrial-orange">
              <div className="flex items-center justify-between border-b border-surface-border pb-2.5">
                <h3 className="text-sm font-bold text-navy-950">Edit Location: {editingLoc.code}</h3>
                <button type="button" onClick={() => setEditingLoc(null)} className="gov-btn-secondary text-xs">Cancel</button>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  updateLocMut.mutate({
                    id: editingLoc.id,
                    code: editLocCode,
                    name: editLocName,
                    department_id: editLocDeptId || undefined,
                    zone_type: editLocZoneType,
                    depth_level_m: editLocDepth.trim() ? Number(editLocDepth) : undefined,
                    risk_classification: editLocRisk,
                  });
                }}
                className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3"
              >
                <div>
                  <label htmlFor="el-code" className="gov-label">Code *</label>
                  <input id="el-code" required value={editLocCode} onChange={(e) => setEditLocCode(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="el-name" className="gov-label">Name *</label>
                  <input id="el-name" required value={editLocName} onChange={(e) => setEditLocName(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="el-dept" className="gov-label">Department</label>
                  <select id="el-dept" value={editLocDeptId} onChange={(e) => setEditLocDeptId(e.target.value)} className="gov-input">
                    <option value="">Keep / Unassigned</option>
                    {departments.filter((d) => d.mine_id === editingLoc.mine_id).map((d) => (
                      <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="el-ztype" className="gov-label">Zone Type</label>
                  <input id="el-ztype" value={editLocZoneType} onChange={(e) => setEditLocZoneType(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="el-depth" className="gov-label">Depth (m)</label>
                  <input id="el-depth" type="number" value={editLocDepth} onChange={(e) => setEditLocDepth(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="el-risk" className="gov-label">Risk Classification</label>
                  <select id="el-risk" value={editLocRisk} onChange={(e) => setEditLocRisk(e.target.value as 'low' | 'medium' | 'high' | 'critical')} className="gov-input">
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                    <option value="critical">Critical</option>
                  </select>
                </div>
                <div className="sm:col-span-3 flex justify-end">
                  <button type="submit" disabled={updateLocMut.isPending} className="gov-btn-accent">
                    Save Location Changes
                  </button>
                </div>
              </form>
            </section>
          )}

          <div className="gov-card p-3 flex items-center gap-3">
            <label htmlFor="filter-loc-mine" className="text-xs font-semibold text-slate-700">Filter by Mine:</label>
            <select id="filter-loc-mine" value={locFilterMine} onChange={(e) => setLocFilterMine(e.target.value)} className="gov-input w-auto min-w-[220px]">
              <option value="">All Configured Mines</option>
              {mines.map((m) => (
                <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
              ))}
            </select>
          </div>

          <section className="gov-card overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-navy-50 text-slate-700 uppercase border-b border-surface-border">
                <tr>
                  <th className="px-3.5 py-2.5">Mine</th>
                  <th className="px-3.5 py-2.5">Code</th>
                  <th className="px-3.5 py-2.5">Zone Name</th>
                  <th className="px-3.5 py-2.5">Department</th>
                  <th className="px-3.5 py-2.5">Type / Depth</th>
                  <th className="px-3.5 py-2.5">Risk</th>
                  <th className="px-3.5 py-2.5">Status</th>
                  <th className="px-3.5 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border">
                {loadingLocs ? (
                  <tr><td colSpan={8} className="px-4 py-6 text-center text-slate-500">Loading locations...</td></tr>
                ) : filteredLocations.length === 0 ? (
                  <tr><td colSpan={8} className="px-4 py-6 text-center text-slate-500">No mine locations configured.</td></tr>
                ) : (
                  filteredLocations.map((l) => (
                    <tr key={l.id} className="hover:bg-slate-50">
                      <td className="px-3.5 py-2.5 text-slate-600">{mineById.get(l.mine_id)?.code || l.mine_id}</td>
                      <td className="px-3.5 py-2.5 font-semibold text-navy-900">{l.code}</td>
                      <td className="px-3.5 py-2.5 font-medium text-slate-900">{l.name}</td>
                      <td className="px-3.5 py-2.5 text-slate-600">{l.department_id ? deptById.get(l.department_id)?.name || '—' : 'Shared'}</td>
                      <td className="px-3.5 py-2.5 capitalize">{l.zone_type}{l.depth_level_m !== null && l.depth_level_m !== undefined ? ` (${l.depth_level_m}m)` : ''}</td>
                      <td className="px-3.5 py-2.5"><StatusBadge value={l.risk_classification} /></td>
                      <td className="px-3.5 py-2.5"><StatusBadge value={l.is_active ? 'active' : 'inactive'} /></td>
                      <td className="px-3.5 py-2.5 text-right space-x-1.5 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingLoc(l);
                            setEditLocCode(l.code);
                            setEditLocName(l.name);
                            setEditLocDeptId(l.department_id || '');
                            setEditLocZoneType(l.zone_type);
                            setEditLocDepth(l.depth_level_m !== null && l.depth_level_m !== undefined ? String(l.depth_level_m) : '');
                            setEditLocRisk(l.risk_classification as 'low' | 'medium' | 'high' | 'critical');
                          }}
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          <Edit3 className="h-3 w-3" /> Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => updateLocMut.mutate({ id: l.id, is_active: !l.is_active })}
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          {l.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>
        </div>
      )}

      {/* TAB 4: USERS & ROLES */}
      {activeTab === 'users' && (
        <div className="space-y-5">
          <section className="gov-card p-5 border-l-4 border-l-navy-900">
            <h2 className="text-sm font-bold text-navy-950 flex items-center gap-2">
              <Plus className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
              Provision Operational User Account
            </h2>
            <p className="mt-1 text-xs text-slate-600">
              All operational roles require a mine and department assignment. User accounts are separate from Workforce Profiles (not every mine worker requires portal login).
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createUserMut.mutate();
              }}
              className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3"
            >
              <div>
                <label htmlFor="u-name" className="gov-label">Full Name *</label>
                <input id="u-name" required minLength={2} value={uFullName} onChange={(e) => setUFullName(e.target.value)} className="gov-input" />
              </div>
              <div>
                <label htmlFor="u-email" className="gov-label">Official Email *</label>
                <input id="u-email" type="email" required value={uEmail} onChange={(e) => setUEmail(e.target.value)} className="gov-input" />
              </div>
              <div>
                <label htmlFor="u-pass" className="gov-label">Initial Password *</label>
                <input id="u-pass" type="password" required minLength={8} value={uPassword} onChange={(e) => setUPassword(e.target.value)} placeholder="8+ chars, upper/lower/digit/symbol" className="gov-input" />
              </div>
              <div>
                <label htmlFor="u-emp" className="gov-label">Employee Code (Optional)</label>
                <input id="u-emp" value={uEmpCode} onChange={(e) => setUEmpCode(e.target.value)} placeholder="Auto-generated if blank" className="gov-input" />
              </div>
              <div>
                <label htmlFor="u-phone" className="gov-label">Phone Number</label>
                <input id="u-phone" value={uPhone} onChange={(e) => setUPhone(e.target.value)} className="gov-input" />
              </div>
              <div>
                <label htmlFor="u-mine" className="gov-label">Assigned Mine {!isCreatingSuperAdmin && '*'}</label>
                <select
                  id="u-mine"
                  required={!isCreatingSuperAdmin}
                  value={resolvedUserMine}
                  onChange={(e) => {
                    setUMineId(e.target.value);
                    setUDeptId('');
                    setULocId('');
                  }}
                  className="gov-input"
                >
                  <option value="">{isCreatingSuperAdmin ? 'Platform-Wide Scope' : 'Select mine...'}</option>
                  {mines.map((m) => (
                    <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="u-dept" className="gov-label">Assigned Department {!isCreatingSuperAdmin && '*'}</label>
                <select
                  id="u-dept"
                  required={!isCreatingSuperAdmin}
                  value={uDeptId}
                  onChange={(e) => setUDeptId(e.target.value)}
                  className="gov-input"
                >
                  <option value="">Select department...</option>
                  {userDeptsForMine.map((d) => (
                    <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="u-loc" className="gov-label">Assigned Location / Zone (Optional)</label>
                <select id="u-loc" value={uLocId} onChange={(e) => setULocId(e.target.value)} className="gov-input">
                  <option value="">All mine zones</option>
                  {userLocsForMine.map((l) => (
                    <option key={l.id} value={l.id}>{l.code} — {l.name}</option>
                  ))}
                </select>
              </div>
              <div className="sm:col-span-3">
                <span className="gov-label">Assigned RBAC Role(s) *</span>
                <div className="mt-1.5 flex flex-wrap gap-3 rounded border border-surface-border bg-surface-muted p-3">
                  {ALL_ROLE_CODES.map((code) => (
                    <label key={code} className="inline-flex items-center gap-1.5 text-xs text-slate-800 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={uRoles.includes(code)}
                        onChange={() => toggleRoleIn(uRoles, code, setURoles)}
                      />
                      <span>{ROLE_LABELS[code]}</span>
                    </label>
                  ))}
                </div>
              </div>
              <div className="sm:col-span-3 flex justify-end">
                <button type="submit" disabled={createUserMut.isPending} className="gov-btn-primary">
                  {createUserMut.isPending ? 'Provisioning...' : 'Create User Account'}
                </button>
              </div>
            </form>
          </section>

          {editingUser && (
            <section className="gov-card p-5 border-t-4 border-t-industrial-orange space-y-4">
              <div className="flex items-center justify-between border-b border-surface-border pb-2.5">
                <div>
                  <h3 className="text-sm font-bold text-navy-950">Edit User & Role Assignment: {editingUser.email}</h3>
                  <p className="text-xs text-slate-600">Changes take effect immediately and are recorded in the audit log.</p>
                </div>
                <button type="button" onClick={() => setEditingUser(null)} className="gov-btn-secondary text-xs">Cancel</button>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  updateUserMut.mutate();
                }}
                className="grid grid-cols-1 gap-4 sm:grid-cols-3"
              >
                <div>
                  <label htmlFor="eu-name" className="gov-label">Full Name *</label>
                  <input id="eu-name" required value={editUserName} onChange={(e) => setEditUserName(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="eu-emp" className="gov-label">Employee Code</label>
                  <input id="eu-emp" value={editUserEmpCode} onChange={(e) => setEditUserEmpCode(e.target.value)} className="gov-input" />
                </div>
                <div>
                  <label htmlFor="eu-status" className="gov-label">Account Status</label>
                  <select id="eu-status" value={editUserStatus} onChange={(e) => setEditUserStatus(e.target.value as 'active' | 'suspended' | 'inactive')} className="gov-input">
                    <option value="active">Active</option>
                    <option value="suspended">Suspended</option>
                    <option value="inactive">Inactive</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="eu-mine" className="gov-label">Assigned Mine</label>
                  <select
                    id="eu-mine"
                    value={editUserMineId}
                    onChange={(e) => {
                      setEditUserMineId(e.target.value);
                      setEditUserDeptId('');
                      setEditUserLocId('');
                    }}
                    className="gov-input"
                  >
                    <option value="">Platform-Wide Scope (Super Admin only)</option>
                    {mines.map((m) => (
                      <option key={m.id} value={m.id}>{m.code} — {m.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="eu-dept" className="gov-label">Assigned Department</label>
                  <select id="eu-dept" value={editUserDeptId} onChange={(e) => setEditUserDeptId(e.target.value)} className="gov-input">
                    <option value="">Select department...</option>
                    {editUserDepts.map((d) => (
                      <option key={d.id} value={d.id}>{d.code} — {d.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="eu-loc" className="gov-label">Assigned Location</label>
                  <select id="eu-loc" value={editUserLocId} onChange={(e) => setEditUserLocId(e.target.value)} className="gov-input">
                    <option value="">All mine zones</option>
                    {editUserLocs.map((l) => (
                      <option key={l.id} value={l.id}>{l.code} — {l.name}</option>
                    ))}
                  </select>
                </div>
                <div className="sm:col-span-3">
                  <span className="gov-label">Assigned RBAC Role(s) *</span>
                  <div className="mt-1.5 flex flex-wrap gap-3 rounded border border-surface-border bg-surface-muted p-3">
                    {ALL_ROLE_CODES.map((code) => (
                      <label key={code} className="inline-flex items-center gap-1.5 text-xs text-slate-800 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={editUserRoles.includes(code)}
                          onChange={() => toggleRoleIn(editUserRoles, code, setEditUserRoles)}
                        />
                        <span>{ROLE_LABELS[code]}</span>
                      </label>
                    ))}
                  </div>
                </div>
                <div className="sm:col-span-3 flex justify-end">
                  <button type="submit" disabled={updateUserMut.isPending} className="gov-btn-accent">
                    {updateUserMut.isPending ? 'Updating...' : 'Save User Changes'}
                  </button>
                </div>
              </form>
            </section>
          )}

          <section className="gov-card overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-navy-50 text-slate-700 uppercase border-b border-surface-border">
                <tr>
                  <th className="px-3.5 py-2.5">User & Email</th>
                  <th className="px-3.5 py-2.5">Emp. Code</th>
                  <th className="px-3.5 py-2.5">Roles</th>
                  <th className="px-3.5 py-2.5">Mine / Department / Zone</th>
                  <th className="px-3.5 py-2.5">Status</th>
                  <th className="px-3.5 py-2.5">Last Login</th>
                  <th className="px-3.5 py-2.5 text-right">Manage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border">
                {loadingUsers ? (
                  <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">Loading users...</td></tr>
                ) : !usersData?.items.length ? (
                  <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-500">No users found.</td></tr>
                ) : (
                  usersData.items.map((u) => (
                    <tr key={u.id} className="hover:bg-slate-50">
                      <td className="px-3.5 py-2.5">
                        <div className="font-semibold text-slate-900">{u.full_name}</div>
                        <div className="text-[11px] text-slate-500">{u.email}</div>
                      </td>
                      <td className="px-3.5 py-2.5 font-mono text-[11px] text-navy-900">{u.employee_code || '—'}</td>
                      <td className="px-3.5 py-2.5">
                        <div className="flex flex-wrap gap-1">
                          {u.roles.map((r) => (
                            <span key={r} className="rounded bg-navy-100 px-2 py-0.5 text-[11px] font-medium text-navy-900">
                              {ROLE_LABELS[r] || r}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="px-3.5 py-2.5 text-slate-700">
                        <div>{u.mine_name || 'Global Scope'}</div>
                        <div className="text-[11px] text-slate-500">
                          {[u.department_name, u.location_name].filter(Boolean).join(' • ') || '—'}
                        </div>
                      </td>
                      <td className="px-3.5 py-2.5"><StatusBadge value={u.status} /></td>
                      <td className="px-3.5 py-2.5 text-slate-600">
                        {u.last_login_at ? new Date(u.last_login_at).toLocaleString() : 'Never'}
                      </td>
                      <td className="px-3.5 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingUser(u);
                            setEditUserName(u.full_name);
                            setEditUserEmpCode(u.employee_code || '');
                            setEditUserStatus(u.status as 'active' | 'suspended' | 'inactive');
                            setEditUserMineId(u.mine_id || '');
                            setEditUserDeptId(u.department_id || '');
                            setEditUserLocId(u.assigned_location_id || '');
                            setEditUserRoles(u.roles);
                          }}
                          className="gov-btn-secondary px-2.5 py-1 text-xs"
                        >
                          <Edit3 className="h-3 w-3" /> Edit
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>
        </div>
      )}

      {/* TAB 5: RBAC MATRIX */}
      {activeTab === 'rbac' && (
        <section className="space-y-4">
          {loadingRbac ? (
            <div className="gov-card p-6 text-sm text-slate-600">Loading RBAC definitions...</div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {rbacData?.roles.map((r) => (
                <div key={r.id} className="gov-card p-4 space-y-2.5">
                  <div className="flex items-center justify-between border-b border-surface-border pb-2">
                    <div>
                      <h2 className="text-sm font-bold text-navy-950">{r.name}</h2>
                      <div className="text-[11px] font-mono text-slate-500">{r.code}</div>
                    </div>
                    <span className="rounded bg-navy-100 px-2 py-0.5 text-xs font-semibold text-navy-900">
                      {r.permissions.length} permission(s)
                    </span>
                  </div>
                  {r.description && <p className="text-xs text-slate-600">{r.description}</p>}
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {r.permissions.map((perm) => (
                      <span key={perm} className="rounded border border-surface-border bg-surface-muted px-2 py-0.5 font-mono text-[11px] text-slate-700">
                        {perm}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* TAB 6: SYSTEM SETTINGS */}
      {activeTab === 'settings' && (
        <div className="space-y-5">
          <section className="gov-card p-5 border-l-4 border-l-navy-900">
            <h2 className="text-sm font-bold text-navy-950">Create or Update Platform Setting</h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                upsertSettingMut.mutate();
              }}
              className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2"
            >
              <div>
                <label htmlFor="s-key" className="gov-label">Setting Key *</label>
                <input id="s-key" required value={setKey} onChange={(e) => setSetKey(e.target.value)} placeholder="e.g. ai_review_policy" className="gov-input font-mono" />
              </div>
              <div>
                <label htmlFor="s-desc" className="gov-label">Description</label>
                <input id="s-desc" value={setDesc} onChange={(e) => setSetDesc(e.target.value)} placeholder="Purpose of this configuration key" className="gov-input" />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="s-json" className="gov-label">JSON Configuration Object *</label>
                <textarea id="s-json" required rows={4} value={setJson} onChange={(e) => setSetJson(e.target.value)} className="gov-input font-mono text-xs" />
              </div>
              <div className="sm:col-span-2 flex justify-end">
                <button type="submit" disabled={upsertSettingMut.isPending} className="gov-btn-primary">
                  {upsertSettingMut.isPending ? 'Saving...' : 'Save System Setting'}
                </button>
              </div>
            </form>
          </section>

          <section className="gov-card overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-navy-50 text-slate-700 uppercase border-b border-surface-border">
                <tr>
                  <th className="px-3.5 py-2.5">Key</th>
                  <th className="px-3.5 py-2.5">Description</th>
                  <th className="px-3.5 py-2.5">Value (JSON)</th>
                  <th className="px-3.5 py-2.5">Updated</th>
                  <th className="px-3.5 py-2.5 text-right">Edit</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border">
                {loadingSettings ? (
                  <tr><td colSpan={5} className="px-4 py-6 text-center text-slate-500">Loading settings...</td></tr>
                ) : settings.length === 0 ? (
                  <tr><td colSpan={5} className="px-4 py-6 text-center text-slate-500">No system settings configured yet.</td></tr>
                ) : (
                  settings.map((s) => (
                    <tr key={s.key} className="hover:bg-slate-50">
                      <td className="px-3.5 py-2.5 font-mono font-semibold text-navy-900">{s.key}</td>
                      <td className="px-3.5 py-2.5 text-slate-600">{s.description || '—'}</td>
                      <td className="px-3.5 py-2.5 font-mono text-[11px] text-slate-700 max-w-md truncate">
                        {JSON.stringify(s.value_json)}
                      </td>
                      <td className="px-3.5 py-2.5 text-slate-600">{new Date(s.updated_at).toLocaleString()}</td>
                      <td className="px-3.5 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => {
                            setSetKey(s.key);
                            setSetDesc(s.description || '');
                            setSetJson(JSON.stringify(s.value_json, null, 2));
                          }}
                          className="gov-btn-secondary px-2 py-1 text-xs"
                        >
                          Load in Editor
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </div>
  );
}
