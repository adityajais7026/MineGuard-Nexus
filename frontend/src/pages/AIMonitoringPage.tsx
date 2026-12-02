import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  Camera,
  CheckCircle2,
  Eye,
  Info,
  Link2,
  Loader2,
  Search,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react';
import { api, extractErrorMessage, getAccessToken, getApiUrl } from '@/api/client';
import {
  AIInferenceStatusBanner,
  RequiredPpeRulesSelector,
  SafetyViolationAnalysisPanel,
} from '@/components/ai/SafetyViolationAnalysisPanel';
import {
  getAnalysisHistoryBadge,
  getDetectionOverlayColor,
  suggestEscalationCategory,
  validateUploadFile,
  type AIDetectionEvent,
  type DetectionBox,
  type ModelMetadata,
} from '@/components/ai/aiMonitoringHelpers';
import { useAuth } from '@/contexts/AuthContext';
import { PageHeader } from '@/components/ui/PageHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';
import {
  INCIDENT_CATEGORIES,
  INCIDENT_CATEGORY_LABELS,
  type Mine,
  type MineLocation,
} from '@/types';

interface AssignableUser {
  id: string;
  full_name: string;
  roles: string[];
}

function AuthenticatedImage({
  mediaPath,
  alt,
  overlayDetections,
  fallbackImageSize,
}: {
  mediaPath: string;
  alt: string;
  overlayDetections?: DetectionBox[];
  fallbackImageSize?: { width: number; height: number } | null;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [naturalSize, setNaturalSize] = useState<{ width: number; height: number } | null>(null);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setSrc(null);
    setFailed(false);
    setNaturalSize(null);
    const token = getAccessToken();
    fetch(getApiUrl(`/files/ai-media/${mediaPath}`), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!active) return;
        if (blob) {
          objectUrl = URL.createObjectURL(blob);
          setSrc(objectUrl);
        } else {
          setFailed(true);
        }
      })
      .catch(() => {
        if (active) setFailed(true);
      });

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [mediaPath]);

  if (failed) {
    return (
      <div className="flex h-52 items-center justify-center rounded border border-surface-border bg-slate-100 text-xs text-slate-500">
        Media preview unavailable (file not present on storage disk or demo record).
      </div>
    );
  }
  if (!src) {
    return (
      <div className="flex h-52 items-center justify-center rounded border border-surface-border bg-slate-100 text-xs text-slate-500">
        Loading authenticated frame...
      </div>
    );
  }

  const resolvedSize = naturalSize || fallbackImageSize || null;
  const showOverlay = Boolean(
    overlayDetections && overlayDetections.length > 0 && resolvedSize && resolvedSize.width > 0 && resolvedSize.height > 0
  );

  return (
    <div className="flex max-h-80 w-full items-center justify-center overflow-hidden rounded border border-surface-border bg-slate-950">
      <div className="relative inline-block max-h-80 max-w-full">
        <img
          src={src}
          alt={alt}
          onLoad={(e) => {
            const img = e.currentTarget;
            if (img.naturalWidth > 0 && img.naturalHeight > 0) {
              setNaturalSize({ width: img.naturalWidth, height: img.naturalHeight });
            }
          }}
          className="block max-h-80 w-auto max-w-full"
        />
        {showOverlay && resolvedSize && overlayDetections && (
          <svg
            aria-label="Bounding box overlay"
            data-bbox-overlay="true"
            viewBox={`0 0 ${resolvedSize.width} ${resolvedSize.height}`}
            preserveAspectRatio="none"
            className="pointer-events-none absolute inset-0 h-full w-full"
          >
            {overlayDetections.map((det, idx) => {
              const x = Math.max(0, det.bbox.x1);
              const y = Math.max(0, det.bbox.y1);
              const w = Math.max(1, det.bbox.x2 - det.bbox.x1);
              const h = Math.max(1, det.bbox.y2 - det.bbox.y1);
              const color = getDetectionOverlayColor(det.class_name);
              const strokeW = Math.max(2, Math.round(Math.min(resolvedSize.width, resolvedSize.height) / 220));
              const fontSize = Math.max(11, Math.round(Math.min(resolvedSize.width, resolvedSize.height) / 36));
              const labelText = `${det.class_name} ${(det.confidence * 100).toFixed(0)}%`;
              const labelW = Math.max(48, labelText.length * fontSize * 0.62 + 8);
              const labelH = fontSize + 6;
              const labelY = Math.max(0, y - labelH);
              return (
                <g key={idx}>
                  <rect
                    x={x}
                    y={y}
                    width={w}
                    height={h}
                    fill="none"
                    stroke={color}
                    strokeWidth={strokeW}
                  />
                  <rect x={x} y={labelY} width={labelW} height={labelH} fill={color} fillOpacity={0.88} />
                  <text
                    x={x + 4}
                    y={labelY + fontSize}
                    fill="#ffffff"
                    fontSize={fontSize}
                    fontWeight="600"
                    fontFamily="ui-sans-serif, system-ui, sans-serif"
                  >
                    {labelText}
                  </text>
                </g>
              );
            })}
          </svg>
        )}
      </div>
    </div>
  );
}

export function AIMonitoringPage() {
  const { user, hasPermission } = useAuth();
  const qc = useQueryClient();

  const isSuperAdmin = user?.roles.includes('super_admin') ?? false;
  const canUpload = hasPermission('ai_monitoring:upload');
  const canReview = hasPermission('ai_monitoring:review');
  const canAssign = hasPermission('incidents:assign');
  const canConfigureMines = hasPermission('admin:mines');

  // Upload form state
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [mineId, setMineId] = useState(user?.mine_id || '');
  const [locationId, setLocationId] = useState('');
  const [cameraLabel, setCameraLabel] = useState('CAM-PORTAL-01');
  const [confThreshold, setConfThreshold] = useState('0.35');
  const [selectedRequiredPpe, setSelectedRequiredPpe] = useState<string[]>([]);
  const [ppeSelectionInitializedFor, setPpeSelectionInitializedFor] = useState<string | null>(null);
  const [lastAnalyzeResult, setLastAnalyzeResult] = useState<{
    event: AIDetectionEvent;
    deduplicated?: boolean;
    dedup_notice?: string;
  } | null>(null);
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);

  // Filter state
  const [search, setSearch] = useState('');
  const [filterMineId, setFilterMineId] = useState('');
  const [filterReviewStatus, setFilterReviewStatus] = useState('');
  const [violationOnly, setViolationOnly] = useState(false);

  // Inspection & review state
  const [selectedEvent, setSelectedEvent] = useState<AIDetectionEvent | null>(null);
  const [previewMode, setPreviewMode] = useState<'annotated' | 'overlay' | 'original'>('annotated');
  const [reviewNotes, setReviewNotes] = useState('');
  const [createIncident, setCreateIncident] = useState(true);
  const [incidentTitle, setIncidentTitle] = useState('');
  const [incidentCategory, setIncidentCategory] = useState('unsafe_working_conditions');
  const [incidentSeverity, setIncidentSeverity] = useState('high');
  const [assignedTo, setAssignedTo] = useState('');

  // Banners
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const flashSuccess = (msg: string) => {
    setError(null);
    setNotice(msg);
  };

  // Queries
  const { data: modelInfo } = useQuery({
    queryKey: ['ai-model-info'],
    queryFn: async () => (await api.get<ModelMetadata>('/ai-monitoring/model-info')).data,
  });

  useEffect(() => {
    if (!modelInfo?.capabilities) return;
    const modelSig = `${modelInfo.model_name}:${(modelInfo.capabilities.default_required_ppe || []).join(',')}`;
    if (ppeSelectionInitializedFor !== modelSig) {
      setSelectedRequiredPpe(modelInfo.capabilities.default_required_ppe || []);
      setPpeSelectionInitializedFor(modelSig);
    }
  }, [modelInfo, ppeSelectionInitializedFor]);

  const toggleRequiredPpe = (key: string) => {
    const supported = new Set(modelInfo?.capabilities?.supported_ppe_categories || []);
    if (!supported.has(key)) return;
    setSelectedRequiredPpe((prev) =>
      prev.includes(key) ? prev.filter((item) => item !== key) : [...prev, key]
    );
  };

  const { data: eventsData, isLoading, isError, error: queryError } = useQuery({
    queryKey: ['ai-events', search, filterMineId, filterReviewStatus, violationOnly],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (filterMineId) qs.set('mine_id', filterMineId);
      if (filterReviewStatus) qs.set('review_status', filterReviewStatus);
      if (violationOnly) qs.set('violation_only', 'true');
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      return (await api.get<{ items: AIDetectionEvent[]; total: number }>(`/ai-monitoring/events${suffix}`)).data;
    },
  });

  const { data: mines = [] } = useQuery({
    queryKey: ['mines-list'],
    queryFn: async () => (await api.get<Mine[]>('/admin/mines')).data,
  });

  const { data: allLocations = [] } = useQuery({
    queryKey: ['admin-locations'],
    queryFn: async () => (await api.get<MineLocation[]>('/admin/locations')).data,
  });

  const { data: assignable = [] } = useQuery({
    queryKey: ['assignable-users'],
    enabled: canReview && canAssign,
    queryFn: async () => (await api.get<AssignableUser[]>('/admin/assignable-users')).data,
  });

  const resolvedUploadMine = mineId || mines[0]?.id || '';
  const uploadLocations = useMemo(
    () => allLocations.filter((l) => l.mine_id === resolvedUploadMine && l.is_active),
    [allLocations, resolvedUploadMine]
  );

  const events = useMemo(() => eventsData?.items ?? [], [eventsData?.items]);

  const metrics = useMemo(() => {
    let pending = 0;
    let confirmed = 0;
    let escalated = 0;
    for (const ev of events) {
      if (ev.review_status === 'pending_review') pending += 1;
      if (ev.review_status === 'confirmed_violation') confirmed += 1;
      if (ev.linked_incident_id) escalated += 1;
    }
    return { total: events.length, pending, confirmed, escalated };
  }, [events]);

  const selectEventForInspection = (ev: AIDetectionEvent) => {
    setSelectedEvent(ev);
    setPreviewMode('annotated');
    setReviewNotes(ev.review_notes || '');
    setIncidentTitle('');
    setIncidentCategory(
      suggestEscalationCategory(
        ev.detected_classes,
        Boolean(modelInfo?.ppe_model_configured),
        ev.violation_analysis
      )
    );
    const highestFindingSeverity = ev.violation_analysis?.findings?.find(
      (f) => f.finding_type === 'supported_violation' && f.severity !== 'needs_review'
    )?.severity;
    setIncidentSeverity(highestFindingSeverity || (ev.violation_flag ? 'high' : 'medium'));
    setAssignedTo('');
    setCreateIncident(!ev.linked_incident_id);
  };

  // Mutations
  const analyzeMut = useMutation({
    mutationFn: async () => {
      const maxSizeMb = modelInfo?.max_upload_size_mb ?? 25;
      const fileErr = validateUploadFile(file, maxSizeMb);
      if (fileErr) throw new Error(fileErr);
      if (!file) throw new Error('Select an image or video file to analyze.');
      if (!resolvedUploadMine) throw new Error('Configure and select a mine site first.');
      const parsedConf = Number(confThreshold);
      if (Number.isNaN(parsedConf) || parsedConf < 0.1 || parsedConf > 0.95) {
        throw new Error('Confidence threshold must be between 0.10 and 0.95.');
      }
      setAnalyzeError(null);
      setError(null);
      setNotice(null);
      const fd = new FormData();
      fd.append('file', file);
      fd.append('mine_id', resolvedUploadMine);
      if (locationId) fd.append('location_id', locationId);
      if (cameraLabel.trim()) fd.append('camera_label', cameraLabel.trim());
      fd.append('confidence_threshold', String(parsedConf));
      if (modelInfo?.ppe_detection_capable) {
        fd.append('required_ppe', selectedRequiredPpe.join(','));
      }
      return (
        await api.post<{
          event: AIDetectionEvent;
          inference_status?: string;
          deduplicated?: boolean;
          dedup_notice?: string;
        }>('/ai-monitoring/analyze', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
          timeout: 60000,
        })
      ).data;
    },
    onSuccess: (res) => {
      setFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      setAnalyzeError(null);
      setLastAnalyzeResult(res);
      selectEventForInspection(res.event);
      if (res.deduplicated) {
        flashSuccess(
          res.dedup_notice ||
            `Deduplicated upload — showing existing detection event ${res.event.event_code}.`
        );
      } else if (res.event.detections.length === 0) {
        flashSuccess(
          `Inference complete (${res.event.event_code}): No monitored classes detected above cutoff.`
        );
      } else {
        flashSuccess(
          `Inference complete (${res.event.event_code}): ${res.event.detections.length} detection(s) analyzed and logged for officer review.`
        );
      }
      void qc.invalidateQueries({ queryKey: ['ai-events'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      const msg = extractErrorMessage(err);
      setNotice(null);
      setLastAnalyzeResult(null);
      setAnalyzeError(msg);
      setError(msg);
    },
  });

  const reviewMut = useMutation({
    mutationFn: async ({
      id,
      review_status,
    }: {
      id: string;
      review_status: 'confirmed_violation' | 'verified_safe' | 'dismissed';
    }) => {
      const shouldEscalate =
        review_status === 'confirmed_violation' &&
        createIncident &&
        !selectedEvent?.linked_incident_id;
      return (
        await api.post<{
          event: AIDetectionEvent;
          created_incident_id?: string | null;
          created_incident_number?: string | null;
        }>(`/ai-monitoring/events/${id}/review`, {
          review_status,
          review_notes: reviewNotes.trim() || undefined,
          create_incident: shouldEscalate,
          incident_title: shouldEscalate && incidentTitle.trim() ? incidentTitle.trim() : undefined,
          incident_category: shouldEscalate ? incidentCategory : undefined,
          incident_severity: shouldEscalate ? incidentSeverity : 'medium',
          assigned_to: shouldEscalate && assignedTo ? assignedTo : undefined,
        })
      ).data;
    },
    onSuccess: (res) => {
      selectEventForInspection(res.event);
      flashSuccess(
        res.created_incident_number
          ? `Event ${res.event.event_code} marked '${res.event.review_status.replace(/_/g, ' ')}' and linked to Incident ${res.created_incident_number}.`
          : `Event ${res.event.event_code} marked '${res.event.review_status.replace(/_/g, ' ')}'.`
      );
      void qc.invalidateQueries({ queryKey: ['ai-events'] });
      void qc.invalidateQueries({ queryKey: ['incidents'] });
      void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
    },
    onError: (err) => {
      setNotice(null);
      setError(extractErrorMessage(err));
    },
  });

  const hasActiveFilters = Boolean(search.trim() || filterMineId || filterReviewStatus || violationOnly);

  const clearFilters = () => {
    setSearch('');
    setFilterMineId('');
    setFilterReviewStatus('');
    setViolationOnly(false);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI-Powered Safety Monitoring"
        description="Real backend ONNX computer vision PPE and hazard detection with configurable supported-PPE rules, duplicate alert suppression, and mandatory human Safety Officer review."
      />

      {/* Transparent Model Capabilities Banner */}
      {modelInfo && (
        <section className="gov-card border-l-4 border-l-navy-900 bg-navy-50/50 p-4">
          <div className="flex items-start gap-3">
            <Info className="mt-0.5 h-5 w-5 shrink-0 text-navy-900" aria-hidden="true" />
            <div className="space-y-1.5 text-xs text-slate-700">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold text-navy-950">
                  Active Model: {modelInfo.model_name} ({modelInfo.inference_runtime})
                </span>
                <span className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700">
                  License: {modelInfo.license}
                </span>
                {modelInfo.model_available === false && (
                  <span className="rounded border border-red-300 bg-status-critical-bg px-2 py-0.5 text-[11px] font-semibold text-status-critical">
                    {modelInfo.model_status === 'incompatible'
                      ? 'Model Compatibility Error'
                      : modelInfo.model_status === 'runtime_unavailable'
                        ? 'Model Runtime Unavailable'
                        : 'Model Weights Not Provisioned'}
                  </span>
                )}
                {modelInfo.ppe_detection_capable ? (
                  <span className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-status-compliant-bg px-2 py-0.5 text-[11px] font-semibold text-status-compliant">
                    <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                    PPE Detection Model Ready
                  </span>
                ) : modelInfo.model_available ? (
                  <span className="rounded border border-amber-300 bg-status-warning-bg px-2 py-0.5 text-[11px] font-semibold text-status-warning">
                    COCO Baseline Active — Human PPE Verification Required
                  </span>
                ) : null}
              </div>
              <p>{modelInfo.limitations_notice}</p>
              <div>
                <strong>Verified Monitored Classes:</strong>{' '}
                {modelInfo.supported_default_classes.join(', ')} |{' '}
                <strong>Default Confidence:</strong> {modelInfo.confidence_threshold}
                {modelInfo.dedup_window_seconds ? (
                  <>
                    {' '}
                    | <strong>Dedup Window:</strong> {modelInfo.dedup_window_seconds}s
                  </>
                ) : null}
              </div>
            </div>
          </div>
        </section>
      )}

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

      {canUpload && mines.length === 0 && (
        <div className="flex items-center justify-between gap-3 rounded border border-amber-300 bg-status-warning-bg p-3.5 text-xs text-status-warning">
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              No mine sites are configured yet. Configure a mine in Administration before uploading
              monitoring footage for AI inference.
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
      <section aria-label="AI monitoring summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Detection Events
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-950">{metrics.total}</div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Pending Officer Review
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.pending > 0 ? 'text-status-warning' : 'text-slate-700'
            }`}
          >
            {metrics.pending}
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Confirmed Violations
          </div>
          <div
            className={`mt-1 text-2xl font-bold ${
              metrics.confirmed > 0 ? 'text-status-critical' : 'text-slate-700'
            }`}
          >
            {metrics.confirmed}
          </div>
        </div>
        <div className="gov-card p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Escalated to Incidents
          </div>
          <div className="mt-1 text-2xl font-bold text-navy-900">{metrics.escalated}</div>
        </div>
      </section>

      {/* Upload & Inference Form */}
      {canUpload && (
        <section className="gov-card p-5">
          <h2 className="flex items-center gap-2 text-sm font-bold text-navy-950">
            <Camera className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
            Upload Mine Zone Image or Video for AI Detection
          </h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (analyzeMut.isPending) return;
              analyzeMut.mutate();
            }}
            className="mt-4 grid grid-cols-1 items-end gap-4 sm:grid-cols-2 lg:grid-cols-5"
          >
            <div>
              <label htmlFor="ai-mine" className="gov-label">
                Mine Site *
              </label>
              <select
                id="ai-mine"
                required
                value={resolvedUploadMine}
                onChange={(e) => {
                  setMineId(e.target.value);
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
              <label htmlFor="ai-loc" className="gov-label">
                Zone / Camera Location
              </label>
              <select
                id="ai-loc"
                value={locationId}
                onChange={(e) => setLocationId(e.target.value)}
                disabled={!resolvedUploadMine}
                className="gov-input"
              >
                <option value="">General Zone</option>
                {uploadLocations.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="ai-cam" className="gov-label">
                Camera / Feed ID
              </label>
              <input
                id="ai-cam"
                maxLength={120}
                value={cameraLabel}
                onChange={(e) => setCameraLabel(e.target.value)}
                placeholder="CAM-SEAM-01"
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="ai-conf" className="gov-label">
                Confidence Cutoff ({Math.round(Number(confThreshold) * 100)}%)
              </label>
              <input
                id="ai-conf"
                type="number"
                min={0.1}
                max={0.95}
                step={0.05}
                value={confThreshold}
                onChange={(e) => setConfThreshold(e.target.value)}
                className="gov-input"
              />
            </div>

            <div>
              <label htmlFor="ai-file" className="gov-label">
                Media File (JPG/PNG/MP4) <span className="text-status-critical">*</span>
              </label>
              <input
                ref={fileInputRef}
                id="ai-file"
                type="file"
                accept="image/jpeg,image/png,image/webp,video/mp4,video/webm,video/quicktime"
                disabled={analyzeMut.isPending}
                onChange={(e) => {
                  const chosen = e.target.files?.[0] || null;
                  setFile(chosen);
                  setAnalyzeError(null);
                  if (chosen) {
                    const validationErr = validateUploadFile(
                      chosen,
                      modelInfo?.max_upload_size_mb ?? 25
                    );
                    if (validationErr) {
                      setAnalyzeError(validationErr);
                    }
                  }
                }}
                className="gov-input py-1.5 text-xs"
              />
            </div>

            <div className="sm:col-span-2 lg:col-span-5">
              <RequiredPpeRulesSelector
                categories={modelInfo?.capabilities?.ppe_categories}
                selected={selectedRequiredPpe}
                disabled={analyzeMut.isPending || modelInfo?.model_available === false}
                onToggle={toggleRequiredPpe}
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 sm:col-span-2 lg:col-span-5">
              <span className="text-[11px] text-slate-500">
                Max upload size: {modelInfo?.max_upload_size_mb ?? 25} MB · Supported: JPG, PNG, WebP, MP4, WebM
              </span>
              <button
                type="submit"
                disabled={
                  !file ||
                  analyzeMut.isPending ||
                  mines.length === 0 ||
                  modelInfo?.model_available === false
                }
                aria-busy={analyzeMut.isPending}
                className="gov-btn-primary"
              >
                {analyzeMut.isPending ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>Running AI Safety Inference...</span>
                  </>
                ) : modelInfo?.model_available === false ? (
                  <>
                    <AlertCircle className="h-4 w-4" aria-hidden="true" />
                    <span>Model Unavailable</span>
                  </>
                ) : (
                  <>
                    <Upload className="h-4 w-4" aria-hidden="true" />
                    <span>Run AI Safety Inference</span>
                  </>
                )}
              </button>
            </div>
          </form>

          <div className="mt-4">
            <AIInferenceStatusBanner
              modelInfo={modelInfo}
              isPending={analyzeMut.isPending}
              error={analyzeError}
              lastResult={lastAnalyzeResult}
              onDismissError={() => setAnalyzeError(null)}
            />
          </div>
        </section>
      )}

      {/* Selected Event Inspection & Human Review */}
      {selectedEvent && (
        <section className="gov-card border-t-4 border-t-industrial-orange p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-surface-border pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs font-bold text-navy-900">
                  {selectedEvent.event_code}
                </span>
                <StatusBadge value={selectedEvent.review_status} />
                {selectedEvent.violation_flag && <StatusBadge value="warning" />}
                {selectedEvent.source_type === 'demo_simulation' ? (
                  <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-800">
                    Simulated Demo
                  </span>
                ) : selectedEvent.detections.length > 0 ? (
                  <span className="rounded border border-emerald-300 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-emerald-800">
                    Real Inference · {selectedEvent.detections.length} Detection{selectedEvent.detections.length === 1 ? '' : 's'}
                  </span>
                ) : (
                  <span className="rounded border border-slate-300 bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-700">
                    Real Inference · No Objects Detected
                  </span>
                )}
                {selectedEvent.is_demo && (
                  <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                    DEMO
                  </span>
                )}
              </div>
              <p className="mt-1 text-xs text-slate-600">
                {selectedEvent.mine_name}
                {selectedEvent.location_name ? ` · ${selectedEvent.location_name}` : ''} | Camera:{' '}
                {selectedEvent.camera_label || selectedEvent.source_type} | Model:{' '}
                {selectedEvent.model_name} ({selectedEvent.model_version || 'onnx'}) | Uploaded by{' '}
                {selectedEvent.uploader_name || 'Officer'}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setSelectedEvent(null)}
              className="gov-btn-secondary text-xs"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              Close Inspection
            </button>
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
            {/* Evidence Preview */}
            <div className="space-y-2.5 lg:col-span-6">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wide text-slate-600">
                  Evidence Frame
                </span>
                {selectedEvent.source_type === 'image_upload' && selectedEvent.annotated_media_path && (
                  <div className="inline-flex rounded border border-surface-border bg-slate-50 p-0.5 text-[11px]">
                    <button
                      type="button"
                      onClick={() => setPreviewMode('annotated')}
                      className={`rounded px-2 py-0.5 font-medium ${
                        previewMode === 'annotated'
                          ? 'bg-navy-900 text-white'
                          : 'text-slate-600 hover:text-navy-900'
                      }`}
                    >
                      Annotated
                    </button>
                    <button
                      type="button"
                      onClick={() => setPreviewMode('overlay')}
                      className={`rounded px-2 py-0.5 font-medium ${
                        previewMode === 'overlay'
                          ? 'bg-navy-900 text-white'
                          : 'text-slate-600 hover:text-navy-900'
                      }`}
                    >
                      Original + Boxes
                    </button>
                    <button
                      type="button"
                      onClick={() => setPreviewMode('original')}
                      className={`rounded px-2 py-0.5 font-medium ${
                        previewMode === 'original'
                          ? 'bg-navy-900 text-white'
                          : 'text-slate-600 hover:text-navy-900'
                      }`}
                    >
                      Original
                    </button>
                  </div>
                )}
              </div>

              {previewMode === 'annotated' && selectedEvent.annotated_media_path ? (
                <AuthenticatedImage
                  mediaPath={selectedEvent.annotated_media_path}
                  alt={`Annotated detection ${selectedEvent.event_code}`}
                />
              ) : previewMode === 'overlay' &&
                selectedEvent.source_type === 'image_upload' &&
                selectedEvent.media_path ? (
                <AuthenticatedImage
                  mediaPath={selectedEvent.media_path}
                  alt={`Original frame with detection overlay ${selectedEvent.event_code}`}
                  overlayDetections={selectedEvent.detections}
                  fallbackImageSize={selectedEvent.violation_analysis?.image_size}
                />
              ) : selectedEvent.source_type === 'image_upload' && selectedEvent.media_path ? (
                <AuthenticatedImage
                  mediaPath={selectedEvent.media_path}
                  alt={`Original frame ${selectedEvent.event_code}`}
                />
              ) : selectedEvent.is_demo && selectedEvent.source_type === 'demo_simulation' ? (
                <div className="rounded border border-amber-200 bg-amber-50/60 p-6 text-center text-xs text-amber-900">
                  <div className="font-semibold uppercase tracking-wide">Simulated Demonstration Detection Event</div>
                  <p className="mt-1 text-slate-700">
                    This is a clearly flagged demo record for workflow evaluation — not real model inference.
                    Upload a real image or video clip above to run live OpenCV DNN ONNX detection.
                  </p>
                </div>
              ) : (
                <div className="rounded border border-surface-border p-6 text-center text-xs text-slate-500">
                  No preview image available for this record.
                </div>
              )}

              {/* Linked Incident Card */}
              {selectedEvent.linked_incident_id && (
                <div className="rounded border border-blue-200 bg-status-info-bg p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 font-semibold text-navy-950">
                      <Link2 className="h-3.5 w-3.5 text-navy-800" aria-hidden="true" />
                      <span>Linked Incident: {selectedEvent.linked_incident_number}</span>
                    </div>
                    {selectedEvent.linked_incident_status && (
                      <StatusBadge value={selectedEvent.linked_incident_status} />
                    )}
                  </div>
                  <div className="mt-1 text-[11px] text-slate-700">
                    Category:{' '}
                    {selectedEvent.linked_incident_category
                      ? INCIDENT_CATEGORY_LABELS[selectedEvent.linked_incident_category] ||
                        selectedEvent.linked_incident_category
                      : 'Safety Incident'}
                    {selectedEvent.linked_assignee_name
                      ? ` · Assigned to ${selectedEvent.linked_assignee_name}`
                      : ''}
                  </div>
                  <div className="mt-1.5">
                    <Link
                      to="/incidents"
                      className="font-semibold text-navy-900 hover:underline"
                    >
                      Open Incident Management Console →
                    </Link>
                  </div>
                </div>
              )}

              {selectedEvent.reviewer_name && (
                <div className="rounded border border-surface-border bg-surface-muted p-3 text-xs">
                  <div className="font-semibold text-slate-800">
                    Last Reviewed By: {selectedEvent.reviewer_name}
                    {selectedEvent.reviewed_at
                      ? ` (${new Date(selectedEvent.reviewed_at).toLocaleString('en-IN')})`
                      : ''}
                  </div>
                  {selectedEvent.review_notes && (
                    <p className="mt-1 text-slate-600">{selectedEvent.review_notes}</p>
                  )}
                </div>
              )}
            </div>

            {/* Safety Violation Analysis, Detections Table & Human Officer Review */}
            <div className="space-y-4 lg:col-span-6">
              <SafetyViolationAnalysisPanel
                analysis={selectedEvent.violation_analysis}
                detectionsCount={selectedEvent.detections.length}
                sourceType={selectedEvent.source_type}
              />

              <div>
                <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-700">
                  Raw Detected Objects ({selectedEvent.detections.length})
                </h3>
                <div className="max-h-44 overflow-y-auto rounded border border-surface-border">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-navy-50 text-slate-700">
                      <tr>
                        <th className="px-2.5 py-1.5">Class</th>
                        <th className="px-2.5 py-1.5">Confidence</th>
                        <th className="px-2.5 py-1.5">Frame</th>
                        <th className="px-2.5 py-1.5">Bounding Box</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-surface-border">
                      {selectedEvent.detections.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="px-2.5 py-3 text-center text-slate-500">
                            No monitored classes detected above confidence threshold.
                          </td>
                        </tr>
                      ) : (
                        selectedEvent.detections.map((d, idx) => (
                          <tr key={idx}>
                            <td className="px-2.5 py-1.5 font-semibold capitalize">
                              {d.class_name}
                            </td>
                            <td className="px-2.5 py-1.5 tabular-nums">
                              {(d.confidence * 100).toFixed(1)}%
                            </td>
                            <td className="px-2.5 py-1.5 tabular-nums text-slate-600">
                              {d.frame_index !== undefined ? `#${d.frame_index}` : 'Image'}
                            </td>
                            <td className="px-2.5 py-1.5 font-mono text-[11px] text-slate-600">
                              [{Math.round(d.bbox.x1)}, {Math.round(d.bbox.y1)},{' '}
                              {Math.round(d.bbox.x2)}, {Math.round(d.bbox.y2)}]
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              {canReview && (
                <div className="space-y-3 rounded border border-surface-border bg-surface-muted p-3.5">
                  <h3 className="text-xs font-bold uppercase tracking-wide text-navy-950">
                    Safety Officer Verification Decision
                  </h3>
                  <div>
                    <label htmlFor="ai-rev-notes" className="gov-label">
                      Verification Observations
                    </label>
                    <textarea
                      id="ai-rev-notes"
                      rows={2}
                      value={reviewNotes}
                      onChange={(e) => setReviewNotes(e.target.value)}
                      placeholder="Confirm PPE compliance, safe zone clearance, or violation details..."
                      className="gov-input"
                    />
                  </div>

                  {selectedEvent.linked_incident_id ? (
                    <p className="text-xs text-slate-600">
                      This detection event is already linked to{' '}
                      <strong>{selectedEvent.linked_incident_number}</strong>. Updating the review
                      decision will not create a duplicate incident.
                    </p>
                  ) : (
                    <>
                      <label className="flex items-center gap-2 text-xs text-slate-800">
                        <input
                          type="checkbox"
                          checked={createIncident}
                          onChange={(e) => setCreateIncident(e.target.checked)}
                        />
                        Escalate to a formal Safety Incident when confirming violation
                      </label>

                      {createIncident && (
                        <div className="grid grid-cols-1 gap-2.5 rounded border border-surface-border bg-white p-3 sm:grid-cols-2">
                          <div className="sm:col-span-2">
                            <label htmlFor="ai-inc-title" className="gov-label">
                              Incident Title (Optional)
                            </label>
                            <input
                              id="ai-inc-title"
                              value={incidentTitle}
                              onChange={(e) => setIncidentTitle(e.target.value)}
                              placeholder={`Confirmed AI Safety Alert (${selectedEvent.event_code})`}
                              className="gov-input"
                            />
                          </div>
                          <div>
                            <label htmlFor="ai-inc-cat" className="gov-label">
                              Incident Category
                            </label>
                            <select
                              id="ai-inc-cat"
                              value={incidentCategory}
                              onChange={(e) => setIncidentCategory(e.target.value)}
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
                            <label htmlFor="ai-inc-sev" className="gov-label">
                              Incident Severity
                            </label>
                            <select
                              id="ai-inc-sev"
                              value={incidentSeverity}
                              onChange={(e) => setIncidentSeverity(e.target.value)}
                              className="gov-input"
                            >
                              <option value="low">Low</option>
                              <option value="medium">Medium</option>
                              <option value="high">High</option>
                              <option value="critical">Critical</option>
                            </select>
                          </div>
                          {canAssign && (
                            <div className="sm:col-span-2">
                              <label htmlFor="ai-inc-asgn" className="gov-label">
                                Assign Supervisor / Officer (Optional)
                              </label>
                              <select
                                id="ai-inc-asgn"
                                value={assignedTo}
                                onChange={(e) => setAssignedTo(e.target.value)}
                                className="gov-input"
                              >
                                <option value="">— Leave Unassigned (Under Review) —</option>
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
                    </>
                  )}

                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={reviewMut.isPending}
                      onClick={() =>
                        reviewMut.mutate({
                          id: selectedEvent.id,
                          review_status: 'confirmed_violation',
                        })
                      }
                      className="gov-btn-accent text-xs"
                    >
                      Confirm Violation
                    </button>
                    <button
                      type="button"
                      disabled={reviewMut.isPending}
                      onClick={() =>
                        reviewMut.mutate({
                          id: selectedEvent.id,
                          review_status: 'verified_safe',
                        })
                      }
                      className="gov-btn-primary text-xs"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Mark Verified Safe
                    </button>
                    <button
                      type="button"
                      disabled={reviewMut.isPending}
                      onClick={() =>
                        reviewMut.mutate({
                          id: selectedEvent.id,
                          review_status: 'dismissed',
                        })
                      }
                      className="gov-btn-secondary text-xs"
                    >
                      Dismiss
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </section>
      )}

      {/* Filter Bar */}
      <section aria-label="Filter AI detections" className="gov-card p-3.5">
        <div className="grid grid-cols-1 items-center gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div className="relative lg:col-span-2">
            <Search
              className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
              aria-hidden="true"
            />
            <input
              type="text"
              aria-label="Search AI detections"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by event ID, camera, or summary..."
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
                <option key={m.id} value={m.id}>
                  {m.code} — {m.name}
                </option>
              ))}
            </select>
          )}

          <select
            aria-label="Filter by review status"
            value={filterReviewStatus}
            onChange={(e) => setFilterReviewStatus(e.target.value)}
            className="gov-input"
          >
            <option value="">All Review Statuses</option>
            <option value="pending_review">Pending Review</option>
            <option value="confirmed_violation">Confirmed Violation</option>
            <option value="verified_safe">Verified Safe</option>
            <option value="dismissed">Dismissed</option>
          </select>

          <div className="flex items-center justify-between gap-2">
            <label className="flex items-center gap-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={violationOnly}
                onChange={(e) => setViolationOnly(e.target.checked)}
              />
              Flagged only
            </label>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={clearFilters}
                className="gov-btn-secondary px-2.5 py-1 text-xs"
              >
                Reset
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Detection History Table */}
      <section className="gov-card overflow-x-auto">
        <div className="border-b border-surface-border bg-navy-50 px-4 py-3">
          <h2 className="text-xs font-bold uppercase tracking-wide text-navy-950">
            AI Detection Event History
          </h2>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="border-b border-surface-border bg-slate-50 uppercase text-slate-700">
            <tr>
              <th className="px-3.5 py-2.5">Event ID</th>
              <th className="px-3.5 py-2.5">Source / Mine & Zone</th>
              <th className="px-3.5 py-2.5">Detected Classes</th>
              <th className="px-3.5 py-2.5">Violation Analysis</th>
              <th className="px-3.5 py-2.5">Max Conf.</th>
              <th className="px-3.5 py-2.5">Review Status</th>
              <th className="px-3.5 py-2.5">Linked Incident</th>
              <th className="px-3.5 py-2.5">Detected At</th>
              <th className="px-3.5 py-2.5 text-right">Inspect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-border">
            {isLoading ? (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                  Loading detection history...
                </td>
              </tr>
            ) : isError ? (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-status-critical">
                  Failed to load AI events: {extractErrorMessage(queryError)}
                </td>
              </tr>
            ) : !events.length ? (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                  {hasActiveFilters
                    ? 'No AI detection events match the active filters.'
                    : 'No AI detections recorded yet. Upload an image or video above.'}
                </td>
              </tr>
            ) : (
              events.map((ev) => {
                const analysisBadge = getAnalysisHistoryBadge(ev.violation_analysis);
                return (
                <tr
                  key={ev.id}
                  className={
                    selectedEvent?.id === ev.id ? 'bg-navy-50/60' : 'hover:bg-slate-50'
                  }
                >
                  <td className="px-3.5 py-2.5 align-top whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-navy-900">
                        {ev.event_code}
                      </span>
                      {ev.is_demo && (
                        <span className="rounded border border-industrial-orange-border bg-industrial-orange-light px-1.5 py-0.5 text-[10px] font-semibold uppercase text-industrial-orange">
                          DEMO
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <div className="font-medium text-slate-900">
                      {ev.camera_label || ev.source_type}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {ev.mine_name}
                      {ev.location_name ? ` · ${ev.location_name}` : ''}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-slate-700">
                    {ev.detected_classes.length ? ev.detected_classes.join(', ') : 'None'}
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <span
                      className={`inline-block rounded border px-2 py-0.5 text-[11px] font-semibold ${analysisBadge.classes}`}
                    >
                      {analysisBadge.label}
                    </span>
                  </td>
                  <td className="px-3.5 py-2.5 align-top tabular-nums">
                    {(ev.max_confidence * 100).toFixed(1)}%
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    <StatusBadge value={ev.review_status} />
                  </td>
                  <td className="px-3.5 py-2.5 align-top">
                    {ev.linked_incident_number ? (
                      <span className="font-mono text-[11px] font-semibold text-navy-800">
                        {ev.linked_incident_number}
                      </span>
                    ) : (
                      <span className="text-slate-400">—</span>
                    )}
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-slate-600">
                    {new Date(ev.detected_at).toLocaleString('en-IN')}
                  </td>
                  <td className="px-3.5 py-2.5 align-top text-right">
                    <button
                      type="button"
                      onClick={() => selectEventForInspection(ev)}
                      className="gov-btn-secondary px-2.5 py-1 text-xs"
                    >
                      <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                      Review
                    </button>
                  </td>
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
