import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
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
  Lock,
  LogIn,
  Mail,
  Shield,
  ShieldAlert,
  Users,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';

interface DemoAccountEntry {
  role: string;
  label: string;
  description: string;
  scope: string;
}

interface DemoConfigResponse {
  enabled: boolean;
  label?: string | null;
  notice?: string | null;
  accounts: DemoAccountEntry[];
}

const DEMO_ROLE_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  mine_manager: Building2,
  safety_officer: ShieldAlert,
  environmental_officer: Activity,
  compliance_officer: FileCheck2,
  site_supervisor: ClipboardCheck,
  worker: HardHat,
};

const DEFAULT_DEMO_NOTICE =
  'Demo Environment — You are accessing simulated mining operations data. Changes may be visible to other demo users.';

export function LoginPage() {
  const { login, demoLogin } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [demoConfig, setDemoConfig] = useState<DemoConfigResponse | null>(null);
  const [demoLoadingRole, setDemoLoadingRole] = useState<string | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [demoFeedback, setDemoFeedback] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const loadDemoConfig = async () => {
      try {
        const res = await api.get<DemoConfigResponse>('/auth/demo-config');
        if (active && res.data?.enabled && res.data.accounts?.length > 0) {
          setDemoConfig(res.data);
        }
      } catch {
        // Fail closed: keep standard production sign-in screen when unavailable
      }
    };
    void loadDemoConfig();
    return () => {
      active = false;
    };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setDemoError(null);
    setDemoFeedback(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      navigate('/dashboard');
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoLogin = async (acc: DemoAccountEntry) => {
    setError(null);
    setDemoError(null);
    setDemoFeedback(`Authenticating as ${acc.label}...`);
    setDemoLoadingRole(acc.role);
    try {
      await demoLogin(acc.role);
      setDemoFeedback(`Signed in as ${acc.label}. Redirecting to your role dashboard...`);
      navigate('/dashboard');
    } catch (err) {
      setDemoFeedback(null);
      setDemoError(`Unable to sign in as ${acc.label}: ${extractErrorMessage(err)}`);
    } finally {
      setDemoLoadingRole(null);
    }
  };

  const isBusy = submitting || demoLoadingRole !== null;

  return (
    <div className="min-h-screen flex flex-col bg-surface-canvas">
      {/* Top Institutional Banner */}
      <header className="bg-navy-950 text-white border-b-4 border-industrial-orange">
        <div className="mx-auto max-w-6xl px-4 py-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded bg-industrial-orange text-white">
              <Shield className="h-6 w-6" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-lg font-bold tracking-wide">MINEGUARD NEXUS</span>
                {demoConfig?.enabled && (
                  <span className="rounded border border-amber-400/80 bg-amber-500/20 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-amber-200">
                    {demoConfig.label || 'DEMO ENVIRONMENT'}
                  </span>
                )}
              </div>
              <div className="text-xs text-slate-300">
                AI-Based Smart Governance and Compliance Monitoring System for Coal Mines
              </div>
            </div>
          </div>
          <div className="text-xs text-slate-300 font-medium">
            Intelligence. Accountability. Safer Mining.
          </div>
        </div>
      </header>

      <main className="flex-1 flex items-center justify-center px-4 py-10">
        <div className="w-full max-w-5xl space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-stretch">
            {/* Left Institutional Brief */}
            <section className="md:col-span-6 gov-card p-6 bg-navy-900 text-white border-navy-900 flex flex-col justify-between">
              <div>
                <span className="inline-block rounded bg-navy-800 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-200">
                  Unified Governance Portal
                </span>
                <h1 className="mt-4 text-xl font-bold text-white">
                  Authorized Personnel Sign-In
                </h1>
                <p className="mt-2 text-sm text-slate-300 leading-relaxed">
                  Centralized safety monitoring, incident investigation, statutory compliance tracking,
                  environmental sensor supervision, and corrective-action verification across coal mine operations.
                </p>

                <div className="mt-6 space-y-3 border-t border-navy-800 pt-5 text-xs text-slate-200">
                  <div className="flex items-start gap-2.5">
                    <span className="mt-0.5 h-2 w-2 rounded-full bg-industrial-orange shrink-0" />
                    <span>Role-Based Access Control across 7 operational &amp; governance roles.</span>
                  </div>
                  <div className="flex items-start gap-2.5">
                    <span className="mt-0.5 h-2 w-2 rounded-full bg-industrial-orange shrink-0" />
                    <span>Human-verified AI safety vision detections with full audit traceability.</span>
                  </div>
                  <div className="flex items-start gap-2.5">
                    <span className="mt-0.5 h-2 w-2 rounded-full bg-industrial-orange shrink-0" />
                    <span>Structured corrective action workflow from hazard report to closure.</span>
                  </div>
                </div>
              </div>

              <div className="mt-6 rounded border border-navy-700 bg-navy-950/60 p-3 text-[11px] text-slate-300">
                All access attempts and governance actions are recorded in an immutable audit log.
                Public registration is limited to Mine Worker accounts; elevated roles and Super Administrator access are provisioned by an authorized Administrator.
              </div>
            </section>

            {/* Right Standard Email/Password Sign-In Form */}
            <section className="md:col-span-6 gov-card p-6 flex flex-col justify-center">
              <h2 className="text-lg font-bold text-navy-950">Sign In to Your Account</h2>
              <p className="mt-1 text-xs text-slate-600">
                Enter your registered email address and password.
              </p>

              {error && (
                <div
                  role="alert"
                  className="mt-4 flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
                >
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{error}</span>
                </div>
              )}

              <form onSubmit={handleSubmit} className="mt-5 space-y-4">
                <div>
                  <label htmlFor="login-email" className="gov-label">
                    Email Address <span className="text-status-critical">*</span>
                  </label>
                  <div className="relative">
                    <Mail className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
                    <input
                      id="login-email"
                      type="email"
                      required
                      disabled={isBusy}
                      autoComplete="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="officer@mineguard.example"
                      className="gov-input pl-9"
                    />
                  </div>
                </div>

                <div>
                  <label htmlFor="login-password" className="gov-label">
                    Password <span className="text-status-critical">*</span>
                  </label>
                  <div className="relative">
                    <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
                    <input
                      id="login-password"
                      type="password"
                      required
                      disabled={isBusy}
                      autoComplete="current-password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter password"
                      className="gov-input pl-9"
                    />
                  </div>
                </div>

                <button type="submit" disabled={isBusy} className="gov-btn-primary w-full py-2.5">
                  {submitting ? 'Authenticating...' : 'Sign In'}
                </button>
              </form>

              <div className="mt-6 border-t border-surface-border pt-4 flex items-center justify-between text-xs text-slate-600">
                <span>New mine worker?</span>
                <Link to="/register" className="font-semibold text-navy-900 hover:underline">
                  Register Worker Account
                </Link>
              </div>
            </section>
          </div>

          {/* Try Demo Account — 6 Non-Privileged Role Cards (Server-Controlled via ENABLE_DEMO_LOGIN_PANEL) */}
          {demoConfig?.enabled && demoConfig.accounts.length > 0 && (
            <section
              aria-label="Try Demo Account"
              className="gov-card border-l-4 border-l-industrial-orange p-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
                <div className="flex items-center gap-2">
                  <Users className="h-4 w-4 text-navy-900" aria-hidden="true" />
                  <h2 className="text-base font-bold text-navy-950">Try Demo Account</h2>
                  <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-amber-800">
                    DEMO ENVIRONMENT
                  </span>
                </div>
                <span className="text-xs text-slate-600">
                  Instant role-based access via secure backend JWT authentication
                </span>
              </div>

              {/* Mandatory Visible Demo Environment Notice */}
              <div
                role="note"
                className="mt-4 flex items-start gap-2.5 rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950"
              >
                <AlertTriangle className="h-4 w-4 text-industrial-orange shrink-0 mt-0.5" aria-hidden="true" />
                <span className="font-medium">
                  {demoConfig.notice || DEFAULT_DEMO_NOTICE}
                </span>
              </div>

              {demoError && (
                <div
                  role="alert"
                  className="mt-3 flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical"
                >
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{demoError}</span>
                </div>
              )}

              {demoFeedback && !demoError && (
                <div
                  role="status"
                  aria-live="polite"
                  className="mt-3 flex items-center gap-2 rounded border border-emerald-300 bg-status-compliant-bg p-3 text-xs text-status-compliant"
                >
                  {demoLoadingRole ? (
                    <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  )}
                  <span className="font-medium">{demoFeedback}</span>
                </div>
              )}

              <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {demoConfig.accounts.map((acc) => {
                  const Icon = DEMO_ROLE_ICONS[acc.role] || Users;
                  const isCardLoading = demoLoadingRole === acc.role;
                  return (
                    <article
                      key={acc.role}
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
                        disabled={isBusy}
                        onClick={() => void handleDemoLogin(acc)}
                        className="gov-btn-primary mt-4 w-full justify-center py-2 text-xs"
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
          )}
        </div>
      </main>

      <footer className="border-t border-surface-border bg-white px-4 py-3 text-center text-xs text-slate-600">
        MineGuard Nexus Platform — Reference design informed by UX4G &amp; GIGW 3.0 usability standards. Not an official government portal.
      </footer>
    </div>
  );
}
