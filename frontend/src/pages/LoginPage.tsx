import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  Lock,
  Mail,
  Shield,
} from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { DemoLoginPanel } from '@/components/auth/DemoLoginPanel';
import {
  fetchDemoConfigWithRetry,
  type DemoAccountEntry,
  type DemoConfigResponse,
} from '@/components/auth/demoLoginConfig';
import { useAuth } from '@/contexts/AuthContext';

export function LoginPage() {
  const { login, demoLogin } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [demoConfig, setDemoConfig] = useState<DemoConfigResponse | null>(null);
  const [demoRetrying, setDemoRetrying] = useState(false);
  const [demoLoadingRole, setDemoLoadingRole] = useState<string | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [demoFeedback, setDemoFeedback] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const loadDemoConfig = async () => {
      const resolved = await fetchDemoConfigWithRetry(
        async () => {
          const res = await api.get<DemoConfigResponse>('/auth/demo-config', {
            timeout: 25000,
          });
          return res.data;
        },
        {
          maxAttempts: 3,
          retryDelayMs: 2500,
          isActive: () => active,
          onRetry: () => {
            if (active) setDemoRetrying(true);
          },
        }
      );
      if (active) {
        setDemoRetrying(false);
        setDemoConfig(resolved);
      }
    };
    void loadDemoConfig();
    return () => {
      active = false;
    };
  }, []);

  const isBusy = submitting || demoLoadingRole !== null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isBusy) return;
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
    if (isBusy) return;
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

          {demoRetrying && !demoConfig && (
            <div
              role="status"
              aria-live="polite"
              className="rounded border border-surface-border bg-white px-4 py-3 text-center text-xs text-slate-600"
            >
              Connecting to authentication service to check available role sign-in options...
            </div>
          )}

          {/* Try Demo Account — 6 Non-Privileged Role Cards (Server-Controlled via ENABLE_DEMO_LOGIN_PANEL) */}
          <DemoLoginPanel
            config={demoConfig}
            loadingRole={demoLoadingRole}
            disabled={isBusy}
            error={demoError}
            feedback={demoFeedback}
            onSelectRole={(acc) => void handleDemoLogin(acc)}
          />
        </div>
      </main>

      <footer className="border-t border-surface-border bg-white px-4 py-3 text-center text-xs text-slate-600">
        MineGuard Nexus Platform — Reference design informed by UX4G &amp; GIGW 3.0 usability standards. Not an official government portal.
      </footer>
    </div>
  );
}
