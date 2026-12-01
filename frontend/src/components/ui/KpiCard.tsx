import type { LucideIcon } from 'lucide-react';

interface KpiCardProps {
  label: string;
  value: string | number;
  subtext?: string;
  icon: LucideIcon;
  tone?: 'default' | 'warning' | 'critical' | 'compliant';
}

export function KpiCard({ label, value, subtext, icon: Icon, tone = 'default' }: KpiCardProps) {
  const accentBar =
    tone === 'critical'
      ? 'border-l-4 border-l-status-critical'
      : tone === 'warning'
        ? 'border-l-4 border-l-industrial-orange'
        : tone === 'compliant'
          ? 'border-l-4 border-l-status-compliant'
          : 'border-l-4 border-l-navy-900';

  return (
    <div className={`gov-card p-4 ${accentBar}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">{label}</p>
          <p className="mt-1.5 text-2xl font-bold text-slate-900 tabular-nums">{value}</p>
          {subtext && <p className="mt-1 text-xs text-slate-600">{subtext}</p>}
        </div>
        <div className="rounded border border-surface-border bg-navy-50 p-2 text-navy-900">
          <Icon className="h-5 w-5" aria-hidden="true" />
        </div>
      </div>
    </div>
  );
}
