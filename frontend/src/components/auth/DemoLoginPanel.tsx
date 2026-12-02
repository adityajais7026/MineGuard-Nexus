import React from 'react';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  HardHat,
  Loader2,
  LogIn,
  ShieldAlert,
  Users,
} from 'lucide-react';
import {
  DEFAULT_DEMO_NOTICE,
  SHARED_DEMO_WARNING,
  filterAllowedDemoAccounts,
  type AllowedDemoRole,
  type DemoAccountEntry,
  type DemoConfigResponse,
} from '@/components/auth/demoLoginConfig';

const DEMO_ROLE_ICONS: Record<AllowedDemoRole, React.ComponentType<{ className?: string }>> = {
  mine_manager: Building2,
  safety_officer: ShieldAlert,
  environmental_officer: Activity,
  compliance_officer: FileCheck2,
  site_supervisor: ClipboardCheck,
  worker: HardHat,
};

interface DemoLoginPanelProps {
  config: DemoConfigResponse | null;
  loadingRole: string | null;
  disabled: boolean;
  error: string | null;
  feedback: string | null;
  onSelectRole: (account: DemoAccountEntry) => void;
}

export function DemoLoginPanel({
  config,
  loadingRole,
  disabled,
  error,
  feedback,
  onSelectRole,
}: DemoLoginPanelProps) {
  if (!config?.enabled) {
    return null;
  }

  const allowedAccounts = filterAllowedDemoAccounts(config.accounts);
  if (allowedAccounts.length === 0) {
    return null;
  }

  return (
    <section
      aria-label="Try Demo Account"
      className="gov-card border-l-4 border-l-industrial-orange p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
        <div className="flex items-center gap-2">
          <Users className="h-4 w-4 text-navy-900" aria-hidden="true" />
          <h2 className="text-base font-bold text-navy-950">Try Demo Account</h2>
          <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-amber-800">
            {config.label || 'DEMO ENVIRONMENT'}
          </span>
        </div>
        <span className="text-xs text-slate-600">
          One-click role access via server-gated JWT authentication
        </span>
      </div>

      {/* Mandatory Visible Shared-Account & Demo Environment Notice */}
      <div
        role="note"
        className="mt-4 flex items-start gap-2.5 rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950"
      >
        <AlertTriangle className="h-4 w-4 text-industrial-orange shrink-0 mt-0.5" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-medium">{config.notice || DEFAULT_DEMO_NOTICE}</p>
          <p className="text-amber-900">{SHARED_DEMO_WARNING}</p>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
        >
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {feedback && !error && (
        <div
          role="status"
          aria-live="polite"
          className="mt-3 flex items-center gap-2 rounded border border-emerald-300 bg-status-compliant-bg p-3 text-xs text-status-compliant"
        >
          {loadingRole ? (
            <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <span className="font-medium">{feedback}</span>
        </div>
      )}

      <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {allowedAccounts.map((acc) => {
          const Icon = DEMO_ROLE_ICONS[acc.role as AllowedDemoRole] || Users;
          const isCardLoading = loadingRole === acc.role;
          return (
            <article
              key={acc.role}
              data-demo-role={acc.role}
              className="flex flex-col justify-between rounded border border-surface-border bg-white p-4 shadow-sm transition-colors hover:border-navy-700"
            >
              <div>
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded bg-navy-50 text-navy-900 border border-surface-border">
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="text-sm font-bold text-navy-950 truncate">{acc.label}</h3>
                    <p className="text-[11px] text-slate-500 truncate">{acc.scope}</p>
                  </div>
                </div>
                <p className="mt-3 text-xs text-slate-700 leading-relaxed">
                  {acc.description}
                </p>
              </div>

              <button
                type="button"
                disabled={disabled}
                aria-busy={isCardLoading}
                data-demo-login-btn={acc.role}
                onClick={() => onSelectRole(acc)}
                className="gov-btn-primary mt-4 w-full justify-center py-2.5 text-xs"
              >
                {isCardLoading ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    <span>Signing in...</span>
                  </>
                ) : (
                  <>
                    <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Login as {acc.label}</span>
                  </>
                )}
              </button>
            </article>
          );
        })}
      </div>

      <p className="mt-4 text-[11px] text-slate-500">
        Super Administrator access remains private and requires standard email and password sign-in above.
        All demonstration sessions enforce full JWT authentication, RBAC permissions, mine isolation, and audit logging.
      </p>
    </section>
  );
}
