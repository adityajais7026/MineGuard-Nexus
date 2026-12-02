export interface DetectionBox {
  class_name: string;
  confidence: number;
  frame_index?: number;
  bbox: { x1: number; y1: number; x2: number; y2: number };
}

export interface ViolationFindingEvidence {
  frame_index?: number | null;
  person?: DetectionBox | null;
  related_detections: DetectionBox[];
  spatial_metric?: Record<string, unknown> | null;
}

export interface ViolationFinding {
  id: string;
  finding_type: 'supported_violation' | 'uncertain_review';
  rule_code: string;
  incident_category: string;
  violation: string;
  detail: string;
  evidence: ViolationFindingEvidence;
  severity: 'low' | 'medium' | 'high' | 'critical' | 'needs_review';
  severity_label: string;
  recommended_action: string;
  review_status: string;
  review_status_label: string;
  ai_flagged: boolean;
}

export interface PPECategoryCapability {
  key: string;
  label: string;
  supported: boolean;
  positive_supported: boolean;
  negative_supported: boolean;
  default_required: boolean;
  optional_by_default?: boolean;
  unsupported_reason?: string | null;
}

export interface ModelCapabilities {
  model_name: string;
  supported_classes: string[];
  person_supported: boolean;
  ppe_violation_classes_supported: string[];
  positive_ppe_classes_supported: string[];
  supported_ppe_categories?: string[];
  unsupported_ppe_categories?: string[];
  default_required_ppe?: string[];
  ppe_categories?: PPECategoryCapability[];
  fire_smoke_supported: boolean;
  person_vehicle_proximity_supported: boolean;
}

export interface ViolationAnalysis {
  schema_version: string;
  overall_status: 'violations_flagged' | 'manual_review_required' | 'no_violations_detected';
  summary: string;
  disclaimer: string;
  supported_violation_count: number;
  manual_review_count: number;
  detected_object_counts: Record<string, number>;
  confidence_threshold_used: number;
  strong_confidence_floor: number;
  frames_sampled: number;
  image_size?: { width: number; height: number } | null;
  required_ppe_evaluated?: string[];
  optional_ppe_not_required?: string[];
  unsupported_ppe_categories?: string[];
  event_review_status?: string;
  event_review_status_label?: string;
  reconstructed_from_legacy_record?: boolean;
  model_capabilities?: ModelCapabilities;
  findings: ViolationFinding[];
}

export type InferenceStatus =
  | 'completed_with_detections'
  | 'completed_no_detections'
  | 'simulated_demo';

export interface AIDetectionEvent {
  id: string;
  event_code: string;
  source_type: string;
  inference_status?: InferenceStatus;
  camera_label?: string | null;
  model_name: string;
  model_version?: string | null;
  media_path: string;
  annotated_media_path?: string | null;
  mine_id: string;
  mine_name?: string | null;
  location_id?: string | null;
  location_name?: string | null;
  uploaded_by: string;
  uploader_name?: string | null;
  reviewed_by?: string | null;
  reviewer_name?: string | null;
  detections: DetectionBox[];
  detected_classes: string[];
  violation_flag: boolean;
  violation_summary?: string | null;
  violation_analysis?: ViolationAnalysis | null;
  max_confidence: number;
  review_status: string;
  review_notes?: string | null;
  detected_at: string;
  reviewed_at?: string | null;
  is_demo: boolean;
  linked_incident_id?: string | null;
  linked_incident_number?: string | null;
  linked_incident_status?: string | null;
  linked_incident_category?: string | null;
  linked_assignee_name?: string | null;
}

export interface ModelMetadata {
  model_name: string;
  model_source: string;
  inference_runtime: string;
  license: string;
  model_status?: 'ready' | 'missing' | 'incompatible' | 'runtime_unavailable';
  model_available?: boolean;
  load_error?: string | null;
  ppe_model_configured: boolean;
  ppe_detection_capable?: boolean;
  video_inference_supported?: boolean;
  max_upload_size_mb?: number;
  supported_default_classes: string[];
  capabilities?: ModelCapabilities;
  limitations_notice: string;
  confidence_threshold: number;
  dedup_window_seconds?: number;
}

export const PPE_RULE_LABELS: Record<string, string> = {
  helmet: 'Safety Helmet / Hardhat',
  vest: 'High-Visibility Safety Vest',
  mask: 'Respiratory Mask / Respirator',
  gloves: 'Protective Safety Gloves',
  boots: 'Safety Boots / Safety Shoes',
  goggles: 'Protective Safety Goggles',
};

export function formatPpeCategoryList(keys: string[] | undefined | null): string {
  if (!keys || keys.length === 0) return 'None';
  return keys.map((k) => PPE_RULE_LABELS[k] || k).join(', ');
}

export function getDetectionOverlayColor(className: string): string {
  const norm = className.trim().toLowerCase().replace(/[-\s]+/g, '_');
  if (
    norm.startsWith('no_') ||
    norm.startsWith('without_') ||
    norm.startsWith('missing_') ||
    norm.includes('fire') ||
    norm.includes('smoke')
  ) {
    return '#dc2626';
  }
  if (
    ['hardhat', 'helmet', 'hard_hat', 'safety_helmet', 'safety_vest', 'vest', 'mask', 'respirator', 'gloves', 'boots', 'safety_shoes', 'goggles'].includes(
      norm
    )
  ) {
    return '#15803d';
  }
  if (norm === 'person' || norm === 'worker') {
    return '#1d4ed8';
  }
  return '#d97706';
}

export const ALLOWED_AI_MIME_TYPES = new Set([
  'image/jpeg',
  'image/png',
  'image/webp',
  'video/mp4',
  'video/webm',
  'video/quicktime',
]);

export const ALLOWED_AI_EXTENSIONS = new Set([
  '.jpg',
  '.jpeg',
  '.png',
  '.webp',
  '.mp4',
  '.webm',
  '.mov',
]);

export function validateUploadFile(
  file: { name: string; type: string; size: number } | null | undefined,
  maxSizeMb = 25
): string | null {
  if (!file) {
    return 'Select a JPG, PNG, WebP image or MP4/WebM video file to analyze.';
  }
  if (file.size <= 0) {
    return 'Selected file is empty (0 bytes). Choose a valid image or video file.';
  }
  const limitBytes = maxSizeMb * 1024 * 1024;
  if (file.size > limitBytes) {
    return `Selected file exceeds the ${maxSizeMb} MB upload limit.`;
  }
  const normalizedType = (file.type || '').split(';')[0].trim().toLowerCase();
  const dotIdx = file.name.lastIndexOf('.');
  const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : '';
  const typeValid = normalizedType !== '' && ALLOWED_AI_MIME_TYPES.has(normalizedType);
  const extValid = ext !== '' && ALLOWED_AI_EXTENSIONS.has(ext);
  if (!typeValid && !extValid) {
    return `Unsupported file type '${normalizedType || ext || 'unknown'}'. Upload a JPG, PNG, WebP image or MP4/WebM video.`;
  }
  return null;
}

export function formatBbox(bbox: { x1: number; y1: number; x2: number; y2: number }): string {
  return `[${Math.round(bbox.x1)}, ${Math.round(bbox.y1)}, ${Math.round(bbox.x2)}, ${Math.round(bbox.y2)}]`;
}

export function formatConfidence(confidence: number): string {
  return `${(confidence * 100).toFixed(1)}%`;
}

export function getSeverityBadgeClasses(severity: string): string {
  switch (severity) {
    case 'critical':
      return 'border-red-400 bg-status-critical-bg text-status-critical';
    case 'high':
      return 'border-orange-300 bg-orange-50 text-orange-800';
    case 'medium':
      return 'border-amber-300 bg-status-warning-bg text-status-warning';
    case 'low':
      return 'border-blue-300 bg-status-info-bg text-navy-900';
    default:
      return 'border-slate-300 bg-slate-100 text-slate-700';
  }
}

export function getAnalysisHistoryBadge(analysis: ViolationAnalysis | null | undefined): {
  label: string;
  classes: string;
} {
  if (!analysis) {
    return {
      label: 'Pending Analysis',
      classes: 'border-slate-300 bg-slate-100 text-slate-600',
    };
  }
  if (analysis.overall_status === 'violations_flagged') {
    const n = analysis.supported_violation_count;
    return {
      label: `${n} Violation${n === 1 ? '' : 's'} Flagged`,
      classes: 'border-red-300 bg-status-critical-bg text-status-critical',
    };
  }
  if (analysis.overall_status === 'manual_review_required') {
    return {
      label: 'Needs Manual Review',
      classes: 'border-amber-300 bg-status-warning-bg text-status-warning',
    };
  }
  return {
    label: 'No Violations Detected',
    classes: 'border-slate-300 bg-slate-50 text-slate-700',
  };
}

export function suggestEscalationCategory(
  detectedClasses: string[],
  ppeConfigured: boolean,
  analysis?: ViolationAnalysis | null
): string {
  const supportedFinding = analysis?.findings?.find((f) => f.finding_type === 'supported_violation');
  if (supportedFinding?.incident_category) {
    return supportedFinding.incident_category;
  }
  const lower = detectedClasses.map((c) => c.trim().toLowerCase().replace(/[-\s]+/g, '_'));
  if (lower.some((c) => c.includes('fire') || c.includes('smoke'))) return 'fire_hazard';
  if (
    lower.some(
      (c) =>
        c.includes('no_helmet') ||
        c.includes('no_hardhat') ||
        c.includes('no_hard_hat') ||
        c.includes('no_vest') ||
        c.includes('no_safety_vest') ||
        c.includes('no_mask') ||
        c.includes('no_ppe')
    )
  ) {
    return 'ppe_violation';
  }
  if (ppeConfigured && lower.some((c) => c.includes('helmet') || c.includes('hardhat') || c.includes('vest'))) {
    return 'ppe_violation';
  }
  if (
    lower.some((c) =>
      ['truck', 'car', 'bus', 'train', 'motorcycle', 'machinery', 'vehicle'].includes(c)
    )
  ) {
    return 'equipment_hazard';
  }
  return 'unsafe_working_conditions';
}
