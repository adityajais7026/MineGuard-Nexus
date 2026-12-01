import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Edit3,
  Plus,
  Radio,
  RefreshCw,
  Sliders,
  X,
} from 'lucide-react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { SimulatedBadge, StatusBadge } from '@/components/ui/StatusBadge';
import type { Mine, MineLocation } from '@/types';

const ENV_PARAMETERS: Array<{ value: string; label: string; defaultUnit: string; defaultRef: string }> = [
  { value: 'methane', label: 'Methane (CH4)', defaultUnit: '% v/v', defaultRef: 'CMR 2017 Reg. 153' },
  { value: 'co', label: 'Carbon Monoxide (CO)', defaultUnit: 'ppm', defaultRef: 'CMR 2017 Reg. 153' },
  { value: 'carbon_monoxide', label: 'Carbon Monoxide (Legacy Key)', defaultUnit: 'ppm', defaultRef: 'CMR 2017 Reg. 153' },
  { value: 'co2', label: 'Carbon Dioxide (CO2)', defaultUnit: '% v/v', defaultRef: 'CMR 2017 Reg. 153' },
  { value: 'oxygen', label: 'Oxygen (O2)', defaultUnit: '% v/v', defaultRef: 'CMR 2017 Reg. 153' },
  { value: 'pm2_5', label: 'PM2.5 Particulate Matter', defaultUnit: 'µg/m3', defaultRef: 'CPCB NAAQS (24h)' },
  { value: 'pm10', label: 'PM10 Respirable Dust', defaultUnit: 'µg/m3', defaultRef: 'CPCB NAAQS (24h)' },
  { value: 'dust', label: 'Respirable Coal Dust', defaultUnit: 'mg/m3', defaultRef: 'CMR 2017 Reg. 143' },
  { value: 'temperature', label: 'Ambient Temperature', defaultUnit: '°C', defaultRef: 'CMR 2017 Reg. 153' },
  { value: 'humidity', label: 'Relative Humidity', defaultUnit: '%', defaultRef: 'DGMS Circular' },
  { value: 'noise', label: 'Workplace Noise Level', defaultUnit: 'dB(A)', defaultRef: 'DGMS Tech Circular 18' },
  { value: 'water_quality', label: 'Mine Discharge Water Quality (pH)', defaultUnit: 'pH', defaultRef: 'CPCB Effluent Norms' },
  { value: 'air_quality', label: 'Air Quality Index (AQI)', defaultUnit: 'AQI', defaultRef: 'CPCB AQI Scale' },
];

const PARAM_LABEL_MAP: Record<string, string> = Object.fromEntries(
  ENV_PARAMETERS.map((p) => [p.value, p.label])
);

interface SensorRow {
  id: string;
  sensor_code: string;
  name: string;
  parameter_type: string;
  unit: string;
  mine_id: string;
  mine_name?: string | null;
  location_id?: string | null;
  location_name?: string | null;
  data_source: string;
  status: string;
  is_demo: boolean;
  latest_reading_id?: string | null;
  latest_value: number | null;
  latest_alert_level: string;
  latest_is_simulated: boolean;
  latest_notes?: string | null;
  latest_acknowledged?: boolean;
  last_reading_at: string | null;
}

interface ReadingPoint {
  id: string;
  sensor_id: string;
  mine_id: string;
  parameter_type: string;
  value: number;
  unit: string;
  alert_level: string;
  is_simulated: boolean;
  source_protocol: string;
  notes?: string | null;
  recorded_at: string;
}

interface ThresholdRow {
  id: string;
  mine_id: string | null;
  parameter_type: string;
  unit: string;
  warning_min: number | null;
  warning_max: number | null;
  critical_min: number | null;
  critical_max: number | null;
  regulatory_reference: string | null;
  is_active: boolean;
}

interface AssignableUser {
  id: string;
  full_name: string;
  roles: string[];
}

function formatLimitPair(minVal: number | null, maxVal: number | null): string {
  const parts: string[] = [];
  if (minVal !== null && minVal !== undefined) parts.push(`Min ${minVal}`);
  if (maxVal !== null && maxVal !== undefined) parts.push(`Max ${maxVal}`);
  return parts.length ? parts.join(' / ') : '—';
}

function parseOptionalNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isNaN(n) ? null : n;
}

function defaultDueDateInput(): string {
  return new Date(Date.now() + 5 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

export function EnvironmentalPage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const canIngest = hasPermission('environmental:ingest');
  const canManageThresholds = hasPermission('environmental:manage_thresholds');
  const canAcknowledge =
    isSuperAdmin || canIngest || canManageThresholds || hasPermission('environmental:reports');
  const canCreateIncident = hasPermission('incidents:create');
  const canCreateCA = hasPermission('corrective_actions:create');
  const canConfigureMines = hasPermission('admin:mines');

  // Filter & selection state
  const [filterMineId, setFilterMineId] = useState('');
  const [selectedParam, setSelectedParam] = useState('methane');

  // Ingest reading state
  const [ingestSensorId, setIngestSensorId] = useState('');
  const [ingestValue, setIngestValue] = useState('');
  const [ingestSimulated, setIngestSimulated] = useState(true);
  const [ingestNotes, setIngestNotes] = useState('');

  // Register sensor panel state
  const [showAddSensor, setShowAddSensor] = useState(false);
  const [sCode, setSCode] = useState('');
  const [sName, setSName] = useState('');
  const [sParam, setSParam] = useState('methane');
  const [sUnit, setSUnit] = useState('% v/v');
  const [sMineId, setSMineId] = useState(user?.mine_id || '');
  const [sLocId, setSLocId] = useState('');
  const [sSource, setSSource] = useState<'simulated' | 'iot_mqtt' | 'api_bridge' | 'manual_field'>('simulated');

  // Create threshold panel state
  const [showAddThreshold, setShowAddThreshold] = useState(false);
  const [tParam, setTParam] = useState('methane');
  const [tUnit, setTUnit] = useState('% v/v');
  const [tMineId, setTMineId] = useState(isSuperAdmin ? '' : user?.mine_id || '');
  const [tWarnMin, setTWarnMin] = useState('');
  const [tWarnMax, setTWarnMax] = useState('');
  const [tCritMin, setTCritMin] = useState('');
  const [tCritMax, setTCritMax] = useState('');
  const [tRef, setTRef] = useState('CMR 2017 Reg. 153');

  // Edit threshold panel state
  const [editingThreshold, setEditingThreshold] = useState<ThresholdRow | null>(null);
  const [etWarnMin, setEtWarnMin] = useState('');
  const [etWarnMax, setEtWarnMax] = useState('');
  const [etCritMin, setEtCritMin] = useState('');
  const [etCritMax, setEtCritMax] = useState('');
  const [etRef, setEtRef] = useState('');
  const [etActive, setEtActive] = useState(true);

  // Breach -> Corrective Action escalation modal/panel
  const [caSensor, setCaSensor] = useState<SensorRow | null>(null);
  const [caTitle, setCaTitle] = useState('');
  const [caDesc, setCaDesc] = useState('');
  const [caAssigneeId, setCaAssigneeId] = useState('');
  const [caPriority, setCaPriority] = useState('urgent');
  const [caDueDate, setCaDueDate] = useState(defaultDueDateInput());

  // Breach -> Environmental Incident escalation modal/panel
  const [incSensor, setIncSensor] = useState<SensorRow | null>(null);
  const [incTitle, setIncTitle] = useState('');
  const [incDesc, setIncDesc] = useState('');
  const [incCategory, setIncCategory] = useState<'environmental_violation' | 'gas_exposure'>('environmental_violation');
  const [incSeverity, setIncSeverity] = useState<'high' | 'critical' | 'medium'>('critical');

  // Banners
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Queries
  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
  });

  const { data: locations = [] } = useQuery({
    queryKey: ['admin-locations'],
    queryFn: async () => (await api.get<MineLocation[]>('/admin/locations')).data,
  });

  const { data: sensorsData, isLoading: loadingSensors, isError: sensorsErr, error: sensorsErrObj } = useQuery({
    queryKey: ['env-sensors', filterMineId],
    queryFn: async () => {
      const suffix = filterMineId ? `?mine_id=${filterMineId}` : '';
      return (await api.get<{ items: SensorRow[]; total: number }>(`/environmental/sensors${suffix}`)).data;
    },
  });

  const { data: readingsData } = useQuery({
    queryKey: ['env-readings', selectedParam, filterMineId],
    queryFn: async () => {
      const qs = new URLSearchParams({ parameter_type: selectedParam, limit: '40' });
      if (filterMineId) qs.set('mine_id', filterMineId);
      return (await api.get<{ items: ReadingPoint[] }>(`/environmental/readings?${qs}`)).data;
    },
  });

  const { data: thresholds = [] } = useQuery({
    queryKey: ['env-thresholds', filterMineId],
    queryFn: async () => {
      const suffix = filterMineId ? `?mine_id=${filterMineId}` : '';
      return (await api.get<ThresholdRow[]>(`/environmental/thresholds${suffix}`)).data;
    },
  });

  const { data: assignable = [] } = useQuery({
    queryKey: ['assignable-users'],
    enabled: canCreateCA,
    queryFn: async () => (await api.get<AssignableUser[]>('/admin/assignable-users')).data,
  });

  const sensors = useMemo(() => sensorsData?.items ?? [], [sensorsData?.items]);
  const readings = readingsData?.items ?? [];
  const mineById = useMemo(() => new Map(mines.map((m) => [m.id, m])), [mines]);

  const resolvedSensorMine = sMineId || mines[0]?.id || '';
  const sensorLocations = useMemo(
    () => locations.filter((l) => l.mine_id === resolvedSensorMine && l.is_active),
    [locations, resolvedSensorMine]
  );

  // Active threshold for currently charted parameter (mine-specific first, then global)
  const activeParamThreshold = useMemo(() => {
    const matching = thresholds.filter((t) => t.parameter_type === selectedParam && t.is_active);
    const mineMatch = matching.find((t) => t.mine_id !== null);
    return mineMatch || matching[0] || null;
  }, [thresholds, selectedParam]);

  const metrics = useMemo(() => {
    let online = 0;
    let breaches = 0;
    let critical = 0;
    for (const s of sensors) {
      if (s.status === 'online') online += 1;
      if (s.latest_alert_level === 'warning' || s.latest_alert_level === 'critical') breaches += 1;
      if (s.latest_alert_level === 'critical') critical += 1;
    }
    return { totalSensors: sensors.length, online, breaches, critical, thresholdCount: thresholds.length };
  }, [sensors, thresholds]);

  // Mutations
  const createSensorMut = useMutation({
    mutationFn: async () => {
      if (!resolvedSensorMine) throw new Error('Create and select a mine first.');
      return (
        await api.post<SensorRow>('/environmental/sensors', {
          sensor_code: sCode.trim(),
          name: sName.trim(),
          parameter_type: sParam,
          unit: sUnit.trim(),
          mine_id: resolvedSensorMine,
          location_id: sLocId || null,
          data_source: sSource,
          status: 'online',
        })
      ).data;
    },
    onSuccess: (created) => {
      setShowAddSensor(false);
      setSCode('');
      setSName('');
      setSLocId('');
      setSelectedParam(created.parameter_type);
      flashSuccess(`Sensor '${created.sensor_code}' (${created.name}) registered.`);
      void qc.invalidateQueries({ queryKey: ['env-sensors'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const createThresholdMut = useMutation({
    mutationFn: async () =>
      (
        await api.post<ThresholdRow>('/environmental/thresholds', {
          parameter_type: tParam,
          mine_id: tMineId || null,
          unit: tUnit.trim(),
          warning_min: parseOptionalNumber(tWarnMin),
          warning_max: parseOptionalNumber(tWarnMax),
          critical_min: parseOptionalNumber(tCritMin),
          critical_max: parseOptionalNumber(tCritMax),
          regulatory_reference: tRef.trim() || null,
          is_active: true,
        })
      ).data,
    onSuccess: (created) => {
      setShowAddThreshold(false);
      setTWarnMin('');
      setTWarnMax('');
      setTCritMin('');
      setTCritMax('');
      flashSuccess(`Alert threshold configured for '${PARAM_LABEL_MAP[created.parameter_type] || created.parameter_type}'.`);
      void qc.invalidateQueries({ queryKey: ['env-thresholds'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const updateThresholdMut = useMutation({
    mutationFn: async () => {
      if (!editingThreshold) throw new Error('No threshold selected.');
      return (
        await api.put<ThresholdRow>(`/environmental/thresholds/${editingThreshold.id}`, {
          warning_min: parseOptionalNumber(etWarnMin),
          warning_max: parseOptionalNumber(etWarnMax),
          critical_min: parseOptionalNumber(etCritMin),
          critical_max: parseOptionalNumber(etCritMax),
          regulatory_reference: etRef.trim() || null,
          is_active: etActive,
        })
      ).data;
    },
    onSuccess: (updated) => {
      setEditingThreshold(null);
      flashSuccess(`Threshold for '${PARAM_LABEL_MAP[updated.parameter_type] || updated.parameter_type}' updated.`);
      void qc.invalidateQueries({ queryKey: ['env-thresholds'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const simulateMut = useMutation({
    mutationFn: async (injectBreach: boolean) => {
      const qs = new URLSearchParams({ inject_breach: String(injectBreach) });
      if (filterMineId) qs.set('mine_id', filterMineId);
      return (await api.post<{ count: number }>(`/environmental/simulate-cycle?${qs}`)).data;
    },
    onSuccess: (res) => {
      flashSuccess(`Generated ${res.count} explicitly labelled simulated sensor reading(s).`);
      void qc.invalidateQueries({ queryKey: ['env-sensors'] });
      void qc.invalidateQueries({ queryKey: ['env-readings'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const ingestMut = useMutation({
    mutationFn: async () => {
      const targetId = ingestSensorId || sensors[0]?.id;
      if (!targetId) throw new Error('Register and select a sensor first.');
      return (
        await api.post<{ sensor_code: string; value: number; unit: string; alert_level: string }>(
          '/environmental/readings/ingest',
          {
            sensor_id: targetId,
            value: Number(ingestValue),
            is_simulated: ingestSimulated,
            source_protocol: ingestSimulated ? 'api_test' : 'manual_field',
            notes: ingestNotes.trim() || (ingestSimulated ? 'Manual simulated test reading' : 'Field instrument check'),
          }
        )
      ).data;
    },
    onSuccess: (res) => {
      setIngestValue('');
      setIngestNotes('');
      flashSuccess(
        `Recorded ${res.value} ${res.unit} on ${res.sensor_code} (evaluated level: ${res.alert_level.toUpperCase()}).`
      );
      void qc.invalidateQueries({ queryKey: ['env-sensors'] });
      void qc.invalidateQueries({ queryKey: ['env-readings'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const createCaMut = useMutation({
    mutationFn: async () => {
      if (!caSensor) throw new Error('No sensor selected.');
      if (!caAssigneeId) throw new Error('Select a responsible officer or supervisor.');
      return (
        await api.post<{ action_code: string }>('/corrective-actions', {
          title: caTitle.trim(),
          description: caDesc.trim(),
          source_type: 'environmental',
          mine_id: caSensor.mine_id,
          assigned_to: caAssigneeId,
          priority: caPriority,
          due_date: new Date(`${caDueDate}T18:00:00Z`).toISOString(),
        })
      ).data;
    },
    onSuccess: (created) => {
      setCaSensor(null);
      setCaAssigneeId('');
      flashSuccess(`Environmental Corrective Action ${created.action_code} assigned.`);
      void qc.invalidateQueries({ queryKey: ['corrective-actions'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const acknowledgeMut = useMutation({
    mutationFn: async ({ readingId, sensorCode }: { readingId: string; sensorCode: string }) => {
      const res = await api.post<{ id: string; acknowledged: boolean }>(
        `/environmental/readings/${readingId}/acknowledge`,
        { notes: `Alert acknowledged by ${user?.full_name || 'Environmental Officer'} on ${sensorCode}.` }
      );
      return { ...res.data, sensorCode };
    },
    onSuccess: (res) => {
      flashSuccess(`Environmental alert on ${res.sensorCode} acknowledged and logged in audit trail.`);
      void qc.invalidateQueries({ queryKey: ['env-sensors'] });
      void qc.invalidateQueries({ queryKey: ['env-readings'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const createEnvIncidentMut = useMutation({
    mutationFn: async () => {
      if (!incSensor) throw new Error('No sensor selected.');
      return (
        await api.post<{ incident_number: string }>('/incidents', {
          title: incTitle.trim(),
          description: incDesc.trim(),
          category: incCategory,
          severity: incSeverity,
          priority: incSeverity === 'critical' ? 'urgent' : 'high',
          mine_id: incSensor.mine_id,
          location_id: incSensor.location_id || null,
        })
      ).data;
    },
    onSuccess: (created) => {
      setIncSensor(null);
      flashSuccess(`Environmental Incident ${created.incident_number} created and routed to safety/mine leadership.`);
      void qc.invalidateQueries({ queryKey: ['incidents'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const openEditThreshold = (t: ThresholdRow) => {
    setShowAddThreshold(false);
    setEditingThreshold(t);
    setEtWarnMin(t.warning_min !== null ? String(t.warning_min) : '');
    setEtWarnMax(t.warning_max !== null ? String(t.warning_max) : '');
    setEtCritMin(t.critical_min !== null ? String(t.critical_min) : '');
    setEtCritMax(t.critical_max !== null ? String(t.critical_max) : '');
    setEtRef(t.regulatory_reference || '');
    setEtActive(t.is_active);
  };

  const openEscalationCA = (s: SensorRow) => {
    setIncSensor(null);
    setCaSensor(s);
    setCaTitle(
      `Environmental Alert Remediation: ${PARAM_LABEL_MAP[s.parameter_type] || s.parameter_type} (${s.sensor_code})`.slice(0, 200)
    );
    setCaDesc(
      `Sensor ${s.sensor_code} (${s.name}) recorded ${s.latest_value ?? 'N/A'} ${s.unit} (${s.latest_alert_level.toUpperCase()}). Inspect ventilation/mitigation controls and submit remediation evidence.`
    );
    setCaPriority(s.latest_alert_level === 'critical' ? 'urgent' : 'high');
    setCaDueDate(defaultDueDateInput());
  };

  const openEscalationIncident = (s: SensorRow) => {
    setCaSensor(null);
    setIncSensor(s);
    const isGas = ['methane', 'co', 'carbon_monoxide', 'co2', 'oxygen'].includes(s.parameter_type);
    setIncCategory(isGas ? 'gas_exposure' : 'environmental_violation');
    setIncSeverity(s.latest_alert_level === 'critical' ? 'critical' : 'high');
    setIncTitle(
      `${s.latest_alert_level.toUpperCase()} ${PARAM_LABEL_MAP[s.parameter_type] || s.parameter_type} Breach (${s.sensor_code})`.slice(0, 200)
    );
    setIncDesc(
      `Sensor ${s.sensor_code} (${s.name}) at ${s.location_name || s.mine_name || 'Mine Portal'} recorded ${s.latest_value ?? 'N/A'} ${s.unit}, exceeding statutory ${s.latest_alert_level} limits. Immediate field investigation and mitigation required.`
    );
  };

  const chartData = readings.map((r) => ({
    time: new Date(r.recorded_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    value: r.value,
    alert: r.alert_level,
  }));

  const chartHasSimulated = readings.length === 0 || readings.some((r) => r.is_simulated);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Environmental & Gas Monitoring"
        description="Monitor CH4, CO, CO2, O2, PM2.5, PM10, respirable dust, temperature, humidity, workplace noise, and mine water quality thresholds."
        actions={
          <div className="flex flex-wrap gap-2">
            {canManageThresholds && (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setShowAddThreshold(false);
                    setShowAddSensor((v) => !v);
                  }}
                  className="gov-btn-primary text-xs"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  Register Sensor
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setShowAddSensor(false);
                    setEditingThreshold(null);
                    setShowAddThreshold((v) => !v);
                  }}
                  className="gov-btn-secondary text-xs"
                >
                  <Sliders className="h-3.5 w-3.5" aria-hidden="true" />
                  Add Threshold
                </button>
              </>
            )}
            {canIngest && (
              <>
                <button
                  type="button"
                  onClick={() => simulateMut.mutate(false)}
                  disabled={simulateMut.isPending || metrics.online === 0}
                  className="gov-btn-secondary text-xs"
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  Simulate Cycle
                </button>
                <button
                  type="button"
                  onClick={() => simulateMut.mutate(true)}
                  disabled={simulateMut.isPending || metrics.online === 0}
                  className="gov-btn-accent text-xs"
                >
                  <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  Simulate Breach
                </button>
              </>
            )}
          </div>
        }
      />

      {/* Explicit Simulated Telemetry Disclaimer */}
      <div className="gov-card flex flex-wrap items-center justify-between gap-2 border-l-4 border-l-industrial-orange bg-industrial-orange-light/50 p-3.5 text-xs text-slate-800">
        <div>
          <strong>Telemetry Source Notice:</strong> Readings marked{' '}
          <span className="font-semibold">Simulated</span> are synthetic development feeds until
          live underground IoT/MQTT analyzers push to{' '}
          <code className="rounded border border-surface-border bg-white px-1 py-0.5">
            /api/v1/environmental/readings/ingest
          </code>
          .
        </div>
        <SimulatedBadge />
      </div>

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

      {canManageThresholds && mines.length === 0 && (
        <div className="flex items-center justify-between gap-3 rounded border border-amber-300 bg-status-warning-bg p-3.5 text-xs text-status-warning">
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              No mine sites are configured yet. Configure a mine before registering environmental
              sensors.
            </span>
          </div>
          {canConfigureMines && (
            <Link to="/admin" className="gov-btn-secondary shrink-0 text-xs">
              Open Administration
            </Link>
          )}
        </div>
      )}

      {/* KPI Strip + Optional Mine Scope Selector */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Online Sensors
          </div>
          <div className="mt-1 flex items-center gap-2 text-2xl font-bold text-navy-950">
            <Radio className="h-5 w-5 text-navy-800" aria-hidden="true" />
            <span>
              {metrics.online} / {metrics.totalSensors}
            </span>
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Warning / Critical Sensors
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.breaches > 0 ? 'text-status-warning' : 'text-status-compliant'
            }`}
          >
            {metrics.breaches}
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Critical Threshold Breaches
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.critical > 0 ? 'text-status-critical' : 'text-slate-700'
            }`}
          >
            {metrics.critical}
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Active Threshold Rules
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-900">{metrics.thresholdCount}</div>
        </div>
      </div>

      {(isSuperAdmin || mines.length > 1) && (
        <div className="gov-card flex flex-wrap items-center gap-3 p-3 text-xs">
          <label htmlFor="env-mine-filter" className="font-semibold text-navy-950">
            Filter by Mine Site:
          </label>
          <select
            id="env-mine-filter"
            value={filterMineId}
            onChange={(e) => setFilterMineId(e.target.value)}
            className="gov-input w-auto min-w-[220px]"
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

      {/* Register Sensor Panel */}
      {showAddSensor && canManageThresholds && (
        <section className="gov-card border-l-4 border-l-navy-900 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy-950">Register Environmental Sensor</h2>
            <button
              type="button"
              onClick={() => setShowAddSensor(false)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createSensorMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
          >
            <div>
              <label htmlFor="s-code" className="gov-label">
                Sensor Code *
              </label>
              <input
                id="s-code"
                required
                minLength={2}
                maxLength={50}
                value={sCode}
                onChange={(e) => setSCode(e.target.value)}
                placeholder="SENS-PM25-01"
                className="gov-input uppercase"
              />
            </div>
            <div>
              <label htmlFor="s-name" className="gov-label">
                Sensor Name *
              </label>
              <input
                id="s-name"
                required
                minLength={2}
                maxLength={120}
                value={sName}
                onChange={(e) => setSName(e.target.value)}
                placeholder="Main Haulage PM2.5 Monitor"
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="s-param" className="gov-label">
                Parameter *
              </label>
              <select
                id="s-param"
                value={sParam}
                onChange={(e) => {
                  const next = e.target.value;
                  setSParam(next);
                  const found = ENV_PARAMETERS.find((p) => p.value === next);
                  if (found) setSUnit(found.defaultUnit);
                }}
                className="gov-input"
              >
                {ENV_PARAMETERS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="s-unit" className="gov-label">
                Measurement Unit *
              </label>
              <input
                id="s-unit"
                required
                maxLength={20}
                value={sUnit}
                onChange={(e) => setSUnit(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="s-mine" className="gov-label">
                Mine Site *
              </label>
              <select
                id="s-mine"
                required
                value={resolvedSensorMine}
                onChange={(e) => {
                  setSMineId(e.target.value);
                  setSLocId('');
                }}
                disabled={mines.length === 0}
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
              <label htmlFor="s-loc" className="gov-label">
                Zone / Location
              </label>
              <select
                id="s-loc"
                value={sLocId}
                onChange={(e) => setSLocId(e.target.value)}
                className="gov-input"
              >
                <option value="">— Mine-Wide —</option>
                {sensorLocations.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="s-src" className="gov-label">
                Data Source *
              </label>
              <select
                id="s-src"
                value={sSource}
                onChange={(e) =>
                  setSSource(e.target.value as 'simulated' | 'iot_mqtt' | 'api_bridge' | 'manual_field')
                }
                className="gov-input"
              >
                <option value="simulated">Simulated Telemetry Feed</option>
                <option value="iot_mqtt">IoT / MQTT Gateway</option>
                <option value="api_bridge">External API Bridge</option>
                <option value="manual_field">Manual Field Instrument</option>
              </select>
            </div>
            <div className="flex items-end justify-end">
              <button
                type="submit"
                disabled={createSensorMut.isPending || mines.length === 0}
                className="gov-btn-primary w-full justify-center text-xs"
              >
                {createSensorMut.isPending ? 'Saving...' : 'Save Sensor'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Breach -> Corrective Action Escalation Panel */}
      {caSensor && canCreateCA && (
        <section className="gov-card border-l-4 border-l-status-critical p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-navy-950">
                Assign Environmental Corrective Action ({caSensor.sensor_code})
              </h2>
              <p className="text-xs text-slate-600">
                Current reading: {caSensor.latest_value} {caSensor.unit} ({caSensor.latest_alert_level.toUpperCase()})
              </p>
            </div>
            <button
              type="button"
              onClick={() => setCaSensor(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createCaMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3"
          >
            <div className="sm:col-span-3">
              <label htmlFor="env-ca-title" className="gov-label">
                Remediation Title *
              </label>
              <input
                id="env-ca-title"
                required
                minLength={4}
                maxLength={200}
                value={caTitle}
                onChange={(e) => setCaTitle(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="sm:col-span-3">
              <label htmlFor="env-ca-desc" className="gov-label">
                Corrective Instructions *
              </label>
              <textarea
                id="env-ca-desc"
                required
                minLength={5}
                rows={2}
                value={caDesc}
                onChange={(e) => setCaDesc(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="env-ca-asgn" className="gov-label">
                Assign Responsible Officer *
              </label>
              <select
                id="env-ca-asgn"
                required
                value={caAssigneeId}
                onChange={(e) => setCaAssigneeId(e.target.value)}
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
              <label htmlFor="env-ca-pri" className="gov-label">
                Priority
              </label>
              <select
                id="env-ca-pri"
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
              <label htmlFor="env-ca-due" className="gov-label">
                Due Date *
              </label>
              <input
                id="env-ca-due"
                type="date"
                required
                value={caDueDate}
                onChange={(e) => setCaDueDate(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-3">
              <button type="button" onClick={() => setCaSensor(null)} className="gov-btn-secondary">
                Cancel
              </button>
              <button type="submit" disabled={createCaMut.isPending} className="gov-btn-accent">
                {createCaMut.isPending ? 'Assigning...' : 'Assign Corrective Action'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Breach -> Environmental Incident Escalation Panel */}
      {incSensor && canCreateIncident && (
        <section className="gov-card border-l-4 border-l-industrial-orange p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-navy-950">
                Create Environmental / Gas Incident ({incSensor.sensor_code})
              </h2>
              <p className="text-xs text-slate-600">
                Reading: {incSensor.latest_value} {incSensor.unit} ({incSensor.latest_alert_level.toUpperCase()})
              </p>
            </div>
            <button
              type="button"
              onClick={() => setIncSensor(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createEnvIncidentMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2"
          >
            <div className="sm:col-span-2">
              <label htmlFor="env-inc-title" className="gov-label">
                Incident Title *
              </label>
              <input
                id="env-inc-title"
                required
                minLength={4}
                maxLength={200}
                value={incTitle}
                onChange={(e) => setIncTitle(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="sm:col-span-2">
              <label htmlFor="env-inc-desc" className="gov-label">
                Violation &amp; Mitigation Details *
              </label>
              <textarea
                id="env-inc-desc"
                required
                minLength={10}
                rows={2}
                value={incDesc}
                onChange={(e) => setIncDesc(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="env-inc-cat" className="gov-label">
                Category
              </label>
              <select
                id="env-inc-cat"
                value={incCategory}
                onChange={(e) =>
                  setIncCategory(e.target.value as 'environmental_violation' | 'gas_exposure')
                }
                className="gov-input"
              >
                <option value="gas_exposure">Gas Exposure / Methane Risk</option>
                <option value="environmental_violation">Environmental Violation</option>
              </select>
            </div>
            <div>
              <label htmlFor="env-inc-sev" className="gov-label">
                Severity
              </label>
              <select
                id="env-inc-sev"
                value={incSeverity}
                onChange={(e) => setIncSeverity(e.target.value as 'medium' | 'high' | 'critical')}
                className="gov-input"
              >
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </select>
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2">
              <button type="button" onClick={() => setIncSensor(null)} className="gov-btn-secondary">
                Cancel
              </button>
              <button type="submit" disabled={createEnvIncidentMut.isPending} className="gov-btn-accent">
                {createEnvIncidentMut.isPending ? 'Creating...' : 'Create Environmental Incident'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Sensor Cards */}
      <section aria-label="Registered environmental sensors">
        {loadingSensors ? (
          <div className="gov-card p-6 text-center text-xs text-slate-500">
            Loading environmental sensors...
          </div>
        ) : sensorsErr ? (
          <div className="gov-card p-6 text-center text-xs text-status-critical">
            Failed to load sensors: {extractErrorMessage(sensorsErrObj)}
          </div>
        ) : sensors.length === 0 ? (
          <div className="gov-card p-6 text-center text-xs text-slate-500">
            No environmental sensors registered in scope yet.
            {canManageThresholds
              ? ' Click "Register Sensor" above to add CH4, CO, CO2, PM2.5, PM10, noise, or water quality monitors.'
              : ''}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {sensors.map((s) => {
              const isSelected = selectedParam === s.parameter_type;
              const isAlerting =
                s.latest_alert_level === 'warning' || s.latest_alert_level === 'critical';
              return (
                <div
                  key={s.id}
                  className={`gov-card flex flex-col justify-between p-4 transition-colors ${
                    isSelected ? 'border-2 border-navy-900 bg-navy-50/40' : ''
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => setSelectedParam(s.parameter_type)}
                    className="w-full text-left"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                        {s.sensor_code}
                        {s.is_demo && (
                          <span className="rounded border border-amber-300 bg-amber-50 px-1 py-0.5 text-[9px] font-bold uppercase text-amber-800">
                            DEMO
                          </span>
                        )}
                      </span>
                      <StatusBadge value={s.latest_alert_level} />
                    </div>
                    <div className="mt-2 text-xs font-semibold text-navy-950">
                      {PARAM_LABEL_MAP[s.parameter_type] || s.parameter_type.replace(/_/g, ' ')}
                    </div>
                    <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900">
                      {s.latest_value ?? '—'}{' '}
                      <span className="text-xs font-normal text-slate-600">{s.unit}</span>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[11px] text-slate-500">
                      <span>{s.location_name || s.mine_name || 'Mine Portal'}</span>
                      <span
                        className={
                          s.latest_is_simulated
                            ? 'rounded bg-industrial-orange-light px-1.5 py-0.5 font-semibold text-industrial-orange'
                            : 'rounded bg-emerald-50 px-1.5 py-0.5 font-semibold text-status-compliant'
                        }
                      >
                        {s.latest_is_simulated ? 'SIMULATED' : 'Field / IoT'}
                      </span>
                    </div>
                  </button>

                  {isAlerting && (canAcknowledge || canCreateIncident || canCreateCA) && (
                    <div className="mt-3 space-y-1.5 border-t border-surface-border pt-2.5">
                      {canAcknowledge && s.latest_reading_id && (
                        s.latest_acknowledged ? (
                          <div className="flex items-center justify-center gap-1 rounded border border-emerald-300 bg-emerald-50 py-1 text-[11px] font-semibold text-status-compliant">
                            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                            Alert Acknowledged
                          </div>
                        ) : (
                          <button
                            type="button"
                            disabled={acknowledgeMut.isPending}
                            onClick={() =>
                              acknowledgeMut.mutate({
                                readingId: s.latest_reading_id as string,
                                sensorCode: s.sensor_code,
                              })
                            }
                            className="gov-btn-secondary w-full justify-center py-1 text-[11px]"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                            Acknowledge Alert
                          </button>
                        )
                      )}
                      {canCreateIncident && (
                        <button
                          type="button"
                          onClick={() => openEscalationIncident(s)}
                          className="gov-btn-primary w-full justify-center py-1 text-[11px]"
                        >
                          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                          Create Env Incident
                        </button>
                      )}
                      {canCreateCA && (
                        <button
                          type="button"
                          onClick={() => openEscalationCA(s)}
                          className="gov-btn-accent w-full justify-center py-1 text-[11px]"
                        >
                          <ClipboardList className="h-3.5 w-3.5" aria-hidden="true" />
                          Assign Remediation CA
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Historical Trend Chart & Reading Ingestion */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="gov-card p-4 lg:col-span-8">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2.5">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
              <h2 className="text-sm font-bold text-navy-950">
                {PARAM_LABEL_MAP[selectedParam] || selectedParam.replace(/_/g, ' ')} Trend
              </h2>
            </div>
            <div className="flex items-center gap-2">
              <select
                aria-label="Select trend parameter"
                value={selectedParam}
                onChange={(e) => setSelectedParam(e.target.value)}
                className="gov-input w-auto py-1 text-xs"
              >
                {ENV_PARAMETERS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
              {chartHasSimulated ? (
                <SimulatedBadge />
              ) : (
                <span className="rounded border border-emerald-300 bg-status-compliant-bg px-2 py-0.5 text-[11px] font-semibold uppercase text-status-compliant">
                  Field / IoT Feed
                </span>
              )}
            </div>
          </div>

          {chartData.length === 0 ? (
            <div className="flex h-64 items-center justify-center text-xs text-slate-500">
              No telemetry readings recorded yet for{' '}
              {PARAM_LABEL_MAP[selectedParam] || selectedParam}.
            </div>
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 10, right: 20, left: -8, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#475569' }} />
                  <YAxis tick={{ fontSize: 11, fill: '#475569' }} />
                  <Tooltip />
                  {activeParamThreshold?.warning_max !== null &&
                    activeParamThreshold?.warning_max !== undefined && (
                      <ReferenceLine
                        y={activeParamThreshold.warning_max}
                        stroke="#D97706"
                        strokeDasharray="4 4"
                        label={{ value: 'Warn', position: 'insideTopRight', fontSize: 10, fill: '#B45309' }}
                      />
                    )}
                  {activeParamThreshold?.critical_max !== null &&
                    activeParamThreshold?.critical_max !== undefined && (
                      <ReferenceLine
                        y={activeParamThreshold.critical_max}
                        stroke="#DC2626"
                        strokeDasharray="4 4"
                        label={{ value: 'Crit', position: 'insideTopRight', fontSize: 10, fill: '#B91C1C' }}
                      />
                    )}
                  {activeParamThreshold?.warning_min !== null &&
                    activeParamThreshold?.warning_min !== undefined && (
                      <ReferenceLine
                        y={activeParamThreshold.warning_min}
                        stroke="#D97706"
                        strokeDasharray="4 4"
                      />
                    )}
                  {activeParamThreshold?.critical_min !== null &&
                    activeParamThreshold?.critical_min !== undefined && (
                      <ReferenceLine
                        y={activeParamThreshold.critical_min}
                        stroke="#DC2626"
                        strokeDasharray="4 4"
                      />
                    )}
                  <Line
                    type="monotone"
                    dataKey="value"
                    stroke="#0F223D"
                    strokeWidth={2}
                    dot={{ r: 3 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        {canIngest && (
          <section className="gov-card p-4 lg:col-span-4">
            <h2 className="border-b border-surface-border pb-2.5 text-sm font-bold text-navy-950">
              API / Sensor Reading Submission
            </h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                ingestMut.mutate();
              }}
              className="mt-3 space-y-3"
            >
              <div>
                <label htmlFor="env-sensor" className="gov-label">
                  Target Sensor
                </label>
                <select
                  id="env-sensor"
                  value={ingestSensorId || sensors[0]?.id || ''}
                  onChange={(e) => setIngestSensorId(e.target.value)}
                  disabled={sensors.length === 0}
                  className="gov-input"
                >
                  {sensors.length === 0 ? (
                    <option value="">No sensors registered</option>
                  ) : (
                    sensors.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.sensor_code} — {PARAM_LABEL_MAP[s.parameter_type] || s.parameter_type} ({s.unit})
                      </option>
                    ))
                  )}
                </select>
              </div>
              <div>
                <label htmlFor="env-val" className="gov-label">
                  Reading Value *
                </label>
                <input
                  id="env-val"
                  type="number"
                  step="0.01"
                  required
                  value={ingestValue}
                  onChange={(e) => setIngestValue(e.target.value)}
                  placeholder="e.g. 1.35"
                  className="gov-input"
                />
              </div>
              <div>
                <label htmlFor="env-notes" className="gov-label">
                  Measurement Notes
                </label>
                <input
                  id="env-notes"
                  value={ingestNotes}
                  onChange={(e) => setIngestNotes(e.target.value)}
                  placeholder="Shift reading / instrument calibration note..."
                  className="gov-input"
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={ingestSimulated}
                  onChange={(e) => setIngestSimulated(e.target.checked)}
                />
                Mark as Simulated / Test Reading
              </label>
              <button
                type="submit"
                disabled={ingestMut.isPending || sensors.length === 0}
                className="gov-btn-primary w-full justify-center text-xs"
              >
                {ingestMut.isPending ? 'Evaluating...' : 'Submit & Evaluate Threshold'}
              </button>
            </form>
          </section>
        )}
      </div>

      {/* Add Threshold Form */}
      {showAddThreshold && canManageThresholds && (
        <section className="gov-card border-l-4 border-l-navy-900 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy-950">Configure New Alert Threshold</h2>
            <button
              type="button"
              onClick={() => setShowAddThreshold(false)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createThresholdMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4"
          >
            <div>
              <label htmlFor="t-param" className="gov-label">
                Parameter *
              </label>
              <select
                id="t-param"
                value={tParam}
                onChange={(e) => {
                  const next = e.target.value;
                  setTParam(next);
                  const found = ENV_PARAMETERS.find((p) => p.value === next);
                  if (found) {
                    setTUnit(found.defaultUnit);
                    setTRef(found.defaultRef);
                  }
                }}
                className="gov-input"
              >
                {ENV_PARAMETERS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="t-unit" className="gov-label">
                Unit *
              </label>
              <input
                id="t-unit"
                required
                value={tUnit}
                onChange={(e) => setTUnit(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="t-scope" className="gov-label">
                Scope
              </label>
              <select
                id="t-scope"
                value={tMineId}
                onChange={(e) => setTMineId(e.target.value)}
                disabled={!isSuperAdmin}
                className="gov-input"
              >
                {isSuperAdmin && <option value="">Global Standard (All Mines)</option>}
                {mines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.code} — {m.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="t-ref" className="gov-label">
                Regulatory Basis
              </label>
              <input
                id="t-ref"
                value={tRef}
                onChange={(e) => setTRef(e.target.value)}
                placeholder="CMR 2017 / CPCB"
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="t-wmin" className="gov-label">
                Warning Min
              </label>
              <input
                id="t-wmin"
                type="number"
                step="0.01"
                value={tWarnMin}
                onChange={(e) => setTWarnMin(e.target.value)}
                placeholder="Optional"
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="t-wmax" className="gov-label">
                Warning Max
              </label>
              <input
                id="t-wmax"
                type="number"
                step="0.01"
                value={tWarnMax}
                onChange={(e) => setTWarnMax(e.target.value)}
                placeholder="Optional"
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="t-cmin" className="gov-label">
                Critical Min
              </label>
              <input
                id="t-cmin"
                type="number"
                step="0.01"
                value={tCritMin}
                onChange={(e) => setTCritMin(e.target.value)}
                placeholder="Optional"
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="t-cmax" className="gov-label">
                Critical Max
              </label>
              <input
                id="t-cmax"
                type="number"
                step="0.01"
                value={tCritMax}
                onChange={(e) => setTCritMax(e.target.value)}
                placeholder="Optional"
                className="gov-input"
              />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2 lg:col-span-4">
              <button
                type="button"
                onClick={() => setShowAddThreshold(false)}
                className="gov-btn-secondary"
              >
                Cancel
              </button>
              <button type="submit" disabled={createThresholdMut.isPending} className="gov-btn-primary">
                {createThresholdMut.isPending ? 'Saving...' : 'Save Threshold'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Edit Threshold Panel */}
      {editingThreshold && canManageThresholds && (
        <section className="gov-card border-l-4 border-l-industrial-orange p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy-950">
              Edit Threshold: {PARAM_LABEL_MAP[editingThreshold.parameter_type] || editingThreshold.parameter_type} ({editingThreshold.unit})
            </h2>
            <button
              type="button"
              onClick={() => setEditingThreshold(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" /> Close
            </button>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              updateThresholdMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6"
          >
            <div>
              <label htmlFor="et-wmin" className="gov-label">
                Warning Min
              </label>
              <input
                id="et-wmin"
                type="number"
                step="0.01"
                value={etWarnMin}
                onChange={(e) => setEtWarnMin(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="et-wmax" className="gov-label">
                Warning Max
              </label>
              <input
                id="et-wmax"
                type="number"
                step="0.01"
                value={etWarnMax}
                onChange={(e) => setEtWarnMax(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="et-cmin" className="gov-label">
                Critical Min
              </label>
              <input
                id="et-cmin"
                type="number"
                step="0.01"
                value={etCritMin}
                onChange={(e) => setEtCritMin(e.target.value)}
                className="gov-input"
              />
            </div>
            <div>
              <label htmlFor="et-cmax" className="gov-label">
                Critical Max
              </label>
              <input
                id="et-cmax"
                type="number"
                step="0.01"
                value={etCritMax}
                onChange={(e) => setEtCritMax(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="lg:col-span-2">
              <label htmlFor="et-ref" className="gov-label">
                Regulatory Reference
              </label>
              <input
                id="et-ref"
                value={etRef}
                onChange={(e) => setEtRef(e.target.value)}
                className="gov-input"
              />
            </div>
            <div className="flex items-center justify-between sm:col-span-2 lg:col-span-6">
              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={etActive}
                  onChange={(e) => setEtActive(e.target.checked)}
                />
                Threshold Rule Active
              </label>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setEditingThreshold(null)}
                  className="gov-btn-secondary"
                >
                  Cancel
                </button>
                <button type="submit" disabled={updateThresholdMut.isPending} className="gov-btn-primary">
                  {updateThresholdMut.isPending ? 'Updating...' : 'Save Threshold Changes'}
                </button>
              </div>
            </div>
          </form>
        </section>
      )}

      {/* Configured Alert Thresholds Table */}
      <section className="gov-card overflow-x-auto">
        <div className="border-b border-surface-border bg-navy-50 px-4 py-3">
          <h2 className="text-xs font-bold uppercase tracking-wide text-navy-950">
            Configured Environmental Alert Thresholds
          </h2>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-slate-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5">Parameter</th>
              <th className="px-3.5 py-2.5">Scope</th>
              <th className="px-3.5 py-2.5">Unit</th>
              <th className="px-3.5 py-2.5">Warning Limit</th>
              <th className="px-3.5 py-2.5">Critical Limit</th>
              <th className="px-3.5 py-2.5">Regulatory Basis</th>
              <th className="px-3.5 py-2.5">Status</th>
              {canManageThresholds && <th className="px-3.5 py-2.5 text-right">Action</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {thresholds.length === 0 ? (
              <tr>
                <td
                  colSpan={canManageThresholds ? 8 : 7}
                  className="px-4 py-8 text-center text-slate-500"
                >
                  No environmental alert thresholds configured yet.
                </td>
              </tr>
            ) : (
              thresholds.map((t) => {
                const mineObj = t.mine_id ? mineById.get(t.mine_id) : null;
                const canEditThis = canManageThresholds && (isSuperAdmin || t.mine_id !== null);
                return (
                  <tr key={t.id} className="hover:bg-slate-50">
                    <td className="px-3.5 py-2.5 font-semibold text-navy-900">
                      {PARAM_LABEL_MAP[t.parameter_type] || t.parameter_type.replace(/_/g, ' ')}
                    </td>
                    <td className="px-3.5 py-2.5 text-slate-700">
                      {mineObj ? `${mineObj.code}` : t.mine_id ? 'Mine-Specific' : 'Global Standard'}
                    </td>
                    <td className="px-3.5 py-2.5">{t.unit}</td>
                    <td className="px-3.5 py-2.5 tabular-nums">
                      {formatLimitPair(t.warning_min, t.warning_max)}
                    </td>
                    <td className="px-3.5 py-2.5 font-semibold tabular-nums text-status-critical">
                      {formatLimitPair(t.critical_min, t.critical_max)}
                    </td>
                    <td className="px-3.5 py-2.5 text-slate-600">
                      {t.regulatory_reference || '—'}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <StatusBadge value={t.is_active ? 'active' : 'inactive'} />
                    </td>
                    {canManageThresholds && (
                      <td className="px-3.5 py-2.5 text-right">
                        {canEditThis ? (
                          <button
                            type="button"
                            onClick={() => openEditThreshold(t)}
                            className="gov-btn-secondary px-2.5 py-1 text-xs"
                          >
                            <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                            Edit
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-400">Global (Read-only)</span>
                        )}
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
