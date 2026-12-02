import { AlertCircle, AlertTriangle, CheckCircle2, Info, Loader2, ShieldAlert } from 'lucide-react';
import {
  formatBbox,
  formatConfidence,
  formatPpeCategoryList,
  getSeverityBadgeClasses,
  type AIDetectionEvent,
  type ModelMetadata,
  type PPECategoryCapability,
  type ViolationAnalysis,
} from '@/components/ai/aiMonitoringHelpers';

interface RequiredPpeRulesSelectorProps {
  categories: PPECategoryCapability[] | undefined;
  selected: string[];
  disabled?: boolean;
  onToggle: (key: string) => void;
}

export function RequiredPpeRulesSelector({
  categories,
  selected,
  disabled = false,
  onToggle,
}: RequiredPpeRulesSelectorProps) {
  if (!categories || categories.length === 0) {
    return null;
  }

  const supported = categories.filter((c) => c.supported);
  const unsupported = categories.filter((c) => !c.supported);

  return (
    <div
      data-ppe-rules-selector="true"
      className="rounded border border-surface-border bg-surface-muted/50 p-3 text-xs space-y-2"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-bold uppercase tracking-wide text-navy-950">
          Required PPE Rules (Active Model Scope)
        </span>
        <span className="text-[11px] text-slate-500">
          {supported.length > 0
            ? 'Select supported PPE items required in this mine zone. Unsupported categories cannot be enabled.'
            : 'Active baseline model does not classify PPE items — manual inspection required.'}
        </span>
      </div>

      {supported.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {supported.map((cat) => {
            const checked = selected.includes(cat.key);
            return (
              <label
                key={cat.key}
                data-ppe-category={cat.key}
                data-ppe-supported="true"
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded border px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
                  checked
                    ? 'border-navy-700 bg-navy-50 text-navy-950'
                    : 'border-surface-border bg-white text-slate-700 hover:bg-slate-50'
                } ${disabled ? 'cursor-not-allowed opacity-60' : ''}`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => onToggle(cat.key)}
                />
                <span>{cat.label}</span>
                {cat.optional_by_default && (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-normal text-slate-600">
                    Optional
                  </span>
                )}
              </label>
            );
          })}
        </div>
      )}

      {unsupported.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-surface-border/70">
          <span className="text-[11px] font-semibold text-slate-500">Not supported by active model:</span>
          {unsupported.map((cat) => (
            <span
              key={cat.key}
              data-ppe-category={cat.key}
              data-ppe-supported="false"
              aria-disabled="true"
              title={cat.unsupported_reason || 'Not supported by active model'}
              className="inline-flex items-center gap-1 rounded border border-dashed border-slate-300 bg-slate-100 px-2 py-1 text-[11px] text-slate-500"
            >
              <span>{cat.label}</span>
              <span className="rounded bg-slate-200 px-1 py-0.2 text-[9px] font-semibold uppercase text-slate-600">
                Unsupported
              </span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

interface AIInferenceStatusBannerProps {
  modelInfo?: ModelMetadata | null;
  isPending: boolean;
  error: string | null;
  lastResult: {
    event: AIDetectionEvent;
    deduplicated?: boolean;
    dedup_notice?: string;
  } | null;
  onDismissError?: () => void;
}

export function AIInferenceStatusBanner({
  modelInfo,
  isPending,
  error,
  lastResult,
  onDismissError,
}: AIInferenceStatusBannerProps) {
  if (isPending) {
    return (
      <div
        role="status"
        aria-live="polite"
        data-ai-status="loading"
        className="flex items-center gap-2.5 rounded border border-blue-300 bg-status-info-bg p-3 text-xs text-navy-900"
      >
        <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
        <span className="font-medium">
          Running AI safety inference — validating media, executing model detection, and computing grounded Safety Violation Analysis...
        </span>
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        data-ai-status="error"
        className="flex items-start gap-2.5 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
      >
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div className="flex-1 space-y-1">
          <div className="font-semibold">AI Safety Inference Failed</div>
          <p>{error}</p>
        </div>
        {onDismissError && (
          <button type="button" onClick={onDismissError} className="shrink-0 hover:underline">
            Dismiss
          </button>
        )}
      </div>
    );
  }

  if (modelInfo && modelInfo.model_available === false) {
    return (
      <div
        role="alert"
        data-ai-status="model-unavailable"
        className="flex items-start gap-2.5 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
      >
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div className="space-y-1">
          <div className="font-semibold">
            {modelInfo.model_status === 'incompatible'
              ? 'Configured AI Model Failed Compatibility Validation'
              : modelInfo.model_status === 'runtime_unavailable'
                ? 'Configured PyTorch Model Runtime Unavailable'
                : 'AI Model Weights Are Not Provisioned on This Server'}
          </div>
          <p>{modelInfo.load_error || modelInfo.limitations_notice}</p>
        </div>
      </div>
    );
  }

  if (!lastResult) {
    return null;
  }

  const { event, deduplicated, dedup_notice } = lastResult;
  const detCount = event.detections.length;
  const analysis = event.violation_analysis;

  if (detCount === 0) {
    return (
      <div
        role="status"
        data-ai-status="no-results"
        className="flex items-start gap-2.5 rounded border border-slate-300 bg-slate-50 p-3 text-xs text-slate-800"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-navy-800" aria-hidden="true" />
        <div className="space-y-0.5">
          <div className="font-semibold text-navy-950">
            Inference Complete ({event.event_code}) — No Objects Detected Above Confidence Cutoff
          </div>
          <p>
            {analysis?.summary || 'No violations detected by the model.'} Try lowering the confidence
            cutoff if workers or equipment appear small or distant, and verify the frame visually.
          </p>
        </div>
      </div>
    );
  }

  const hasViolations = analysis?.overall_status === 'violations_flagged';
  const needsReview = analysis?.overall_status === 'manual_review_required';
  const bannerClasses = hasViolations
    ? 'border-red-300 bg-status-critical-bg text-status-critical'
    : needsReview
      ? 'border-amber-300 bg-status-warning-bg text-status-warning'
      : 'border-emerald-300 bg-status-compliant-bg text-status-compliant';

  return (
    <div
      role="status"
      data-ai-status="success"
      className={`flex items-start gap-2.5 rounded border p-3 text-xs ${bannerClasses}`}
    >
      {hasViolations ? (
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      ) : needsReview ? (
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      ) : (
        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      )}
      <div className="space-y-0.5">
        <div className="font-semibold">
          {deduplicated
            ? dedup_notice || `Deduplicated upload — showing existing detection event ${event.event_code}.`
            : `Inference Complete (${event.event_code}): ${detCount} object detection(s) logged.`}
        </div>
        {analysis?.summary && <p className="text-slate-800">{analysis.summary}</p>}
      </div>
    </div>
  );
}

interface SafetyViolationAnalysisPanelProps {
  analysis: ViolationAnalysis | null | undefined;
  detectionsCount: number;
  sourceType: string;
}

export function SafetyViolationAnalysisPanel({
  analysis,
  detectionsCount,
  sourceType,
}: SafetyViolationAnalysisPanelProps) {
  if (!analysis) {
    return (
      <div
        data-analysis-panel="unavailable"
        className="rounded border border-slate-300 bg-slate-50 p-3 text-xs text-slate-600"
      >
        Structured Safety Violation Analysis is not available for this record.
      </div>
    );
  }

  const statusBannerStyle =
    analysis.overall_status === 'violations_flagged'
      ? 'border-red-300 bg-status-critical-bg text-status-critical'
      : analysis.overall_status === 'manual_review_required'
        ? 'border-amber-300 bg-status-warning-bg text-status-warning'
        : 'border-slate-300 bg-slate-50 text-slate-800';

  return (
    <section
      aria-label="Safety Violation Analysis"
      data-analysis-status={analysis.overall_status}
      className="space-y-3 rounded border border-surface-border bg-white p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-2.5">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-industrial-orange" aria-hidden="true" />
          <h3 className="text-xs font-bold uppercase tracking-wide text-navy-950">
            Safety Violation Analysis
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
          <span>
            Detected Objects: <strong>{detectionsCount}</strong>
          </span>
          <span>·</span>
          <span>
            Supported Findings: <strong>{analysis.supported_violation_count}</strong>
          </span>
          <span>·</span>
          <span>
            Manual Review Items: <strong>{analysis.manual_review_count}</strong>
          </span>
          {sourceType === 'video_upload' && analysis.frames_sampled > 0 && (
            <>
              <span>·</span>
              <span>
                Frames Sampled: <strong>{analysis.frames_sampled}</strong>
              </span>
            </>
          )}
        </div>
      </div>

      {/* Overall Grounded Status Banner */}
      <div className={`rounded border p-3 text-xs ${statusBannerStyle}`}>
        <div className="font-semibold">{analysis.summary}</div>
        <p className="mt-1 text-[11px] opacity-90">{analysis.disclaimer}</p>
      </div>

      {/* Evaluated PPE Rule Scope & Unsupported Categories */}
      {(analysis.required_ppe_evaluated !== undefined ||
        (analysis.unsupported_ppe_categories && analysis.unsupported_ppe_categories.length > 0)) && (
        <div
          data-analysis-ppe-scope="true"
          className="rounded border border-surface-border bg-surface-muted/40 px-3 py-2 text-[11px] text-slate-700 space-y-1"
        >
          {analysis.required_ppe_evaluated !== undefined && (
            <div>
              <strong className="text-navy-950">Evaluated PPE Rules:</strong>{' '}
              {formatPpeCategoryList(analysis.required_ppe_evaluated)}
              {analysis.optional_ppe_not_required && analysis.optional_ppe_not_required.length > 0 && (
                <span className="text-slate-500">
                  {' '}
                  · Optional (not required): {formatPpeCategoryList(analysis.optional_ppe_not_required)}
                </span>
              )}
            </div>
          )}
          {analysis.unsupported_ppe_categories && analysis.unsupported_ppe_categories.length > 0 && (
            <div className="text-slate-600">
              <strong>Not detected by model:</strong>{' '}
              {formatPpeCategoryList(analysis.unsupported_ppe_categories)}
            </div>
          )}
        </div>
      )}

      {/* Per-Finding Grounded Cards */}
      {analysis.findings.length > 0 && (
        <div className="space-y-2.5">
          {analysis.findings.map((finding) => (
            <article
              key={finding.id}
              data-finding-id={finding.id}
              data-finding-type={finding.finding_type}
              className="rounded border border-surface-border bg-surface-muted/40 p-3 text-xs space-y-2"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[11px] font-bold text-slate-500">
                      {finding.id}
                    </span>
                    <span className="font-bold text-navy-950">Violation:</span>
                    <span className="font-semibold text-slate-900">{finding.violation}</span>
                  </div>
                  <p className="text-[11px] text-slate-600">{finding.detail}</p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                  {finding.finding_type === 'uncertain_review' && (
                    <span className="rounded border border-amber-300 bg-status-warning-bg px-2 py-0.5 text-[11px] font-semibold text-status-warning">
                      Needs human review
                    </span>
                  )}
                  <span
                    data-finding-severity={finding.severity}
                    className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${getSeverityBadgeClasses(finding.severity)}`}
                  >
                    Severity: {finding.severity_label}
                  </span>
                  <span
                    data-finding-review-status={finding.review_status}
                    className="rounded border border-navy-200 bg-navy-50 px-2 py-0.5 text-[11px] font-medium text-navy-900"
                  >
                    {finding.review_status_label}
                  </span>
                </div>
              </div>

              {/* Grounded Detection Evidence */}
              <div className="rounded border border-surface-border bg-white p-2.5 text-[11px] space-y-1">
                <div className="font-semibold text-slate-700">
                  Evidence
                  {finding.evidence.frame_index !== undefined && finding.evidence.frame_index !== null
                    ? ` (Frame #${finding.evidence.frame_index})`
                    : ''}
                  :
                </div>
                <ul className="space-y-1 text-slate-700">
                  {finding.evidence.person && (
                    <li className="font-mono">
                      Person: {finding.evidence.person.class_name} (
                      {formatConfidence(finding.evidence.person.confidence)}) bbox{' '}
                      {formatBbox(finding.evidence.person.bbox)}
                    </li>
                  )}
                  {finding.evidence.related_detections.map((det, idx) => (
                    <li key={idx} className="font-mono">
                      Detection: {det.class_name} ({formatConfidence(det.confidence)}) bbox{' '}
                      {formatBbox(det.bbox)}
                    </li>
                  ))}
                  {!finding.evidence.person && finding.evidence.related_detections.length === 0 && (
                    <li className="text-slate-500">No bounding-box evidence attached.</li>
                  )}
                </ul>
              </div>

              {/* Practical Recommended Action */}
              <div className="text-[11px] text-slate-700">
                <span className="font-semibold text-navy-950">Recommended action:</span>{' '}
                {finding.recommended_action}
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
