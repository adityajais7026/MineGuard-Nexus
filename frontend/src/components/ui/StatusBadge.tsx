import { AlertCircle, AlertTriangle, CheckCircle2, Clock, Info, ShieldAlert, XCircle } from 'lucide-react';

interface StatusBadgeProps {
  value: string;
  size?: 'sm' | 'md';
}

const STATUS_STYLES: Record<
  string,
  { bg: string; text: string; border: string; icon: 'ok' | 'warn' | 'crit' | 'info' | 'clock' | 'x' }
> = {
  compliant: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  resolved: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  closed: { bg: 'bg-slate-100', text: 'text-slate-700', border: 'border-slate-300', icon: 'ok' },
  verified: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  verified_safe: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  completed: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  satisfactory: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  pass: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  normal: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  active: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },
  fit: { bg: 'bg-status-compliant-bg', text: 'text-status-compliant', border: 'border-emerald-300', icon: 'ok' },

  warning: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'warn' },
  high: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'warn' },
  restricted: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'warn' },
  pending: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'clock' },
  on_leave: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'clock' },
  action_required: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'warn' },
  pending_evidence: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'clock' },
  pending_review: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'clock' },
  pending_verification: { bg: 'bg-status-warning-bg', text: 'text-status-warning', border: 'border-amber-300', icon: 'clock' },
  evidence_submitted: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'info' },
  under_review: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'info' },
  investigation: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'info' },
  in_progress: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'clock' },
  assigned: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'info' },
  scheduled: { bg: 'bg-status-info-bg', text: 'text-status-info', border: 'border-blue-300', icon: 'clock' },
  reported: { bg: 'bg-slate-100', text: 'text-slate-800', border: 'border-slate-300', icon: 'info' },
  medium: { bg: 'bg-slate-100', text: 'text-slate-800', border: 'border-slate-300', icon: 'info' },
  low: { bg: 'bg-slate-100', text: 'text-slate-700', border: 'border-slate-300', icon: 'info' },

  critical: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'crit' },
  urgent: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'crit' },
  non_compliant: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'x' },
  confirmed_violation: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'crit' },
  violations_found: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'crit' },
  critical_halt: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'crit' },
  expired: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'x' },
  unfit: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'x' },
  fail: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'x' },
  suspended: { bg: 'bg-status-critical-bg', text: 'text-status-critical', border: 'border-red-300', icon: 'x' },
  inactive: { bg: 'bg-slate-100', text: 'text-slate-600', border: 'border-slate-300', icon: 'x' },
  dismissed: { bg: 'bg-slate-100', text: 'text-slate-600', border: 'border-slate-300', icon: 'x' },
};

export function StatusBadge({ value, size = 'sm' }: StatusBadgeProps) {
  const key = (value || 'unknown').toLowerCase();
  const cfg = STATUS_STYLES[key] || {
    bg: 'bg-slate-100',
    text: 'text-slate-700',
    border: 'border-slate-300',
    icon: 'info' as const,
  };

  const iconSize = size === 'sm' ? 'h-3.5 w-3.5' : 'h-4 w-4';
  const IconComp =
    cfg.icon === 'ok'
      ? CheckCircle2
      : cfg.icon === 'warn'
        ? AlertTriangle
        : cfg.icon === 'crit'
          ? ShieldAlert
          : cfg.icon === 'clock'
            ? Clock
            : cfg.icon === 'x'
              ? XCircle
              : Info;

  const label = value.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-medium ${
        size === 'sm' ? 'text-xs' : 'text-xs'
      } ${cfg.bg} ${cfg.text} ${cfg.border}`}
    >
      <IconComp className={iconSize} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

export function SimulatedBadge() {
  return (
    <span
      title="Synthetic telemetry generated for demonstration until live field IoT sensors connect"
      className="inline-flex items-center gap-1 rounded border border-industrial-orange-border bg-industrial-orange-light px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-industrial-orange"
    >
      <AlertCircle className="h-3 w-3" aria-hidden="true" />
      <span>Simulated Feed</span>
    </span>
  );
}
