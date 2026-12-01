import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, Shield, UserPlus } from 'lucide-react';
import { api, extractErrorMessage } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';

interface PublicMine {
  id: string;
  code: string;
  name: string;
}

interface PublicDepartment {
  id: string;
  mine_id: string;
  code: string;
  name: string;
}

export function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();

  const [mines, setMines] = useState<PublicMine[]>([]);
  const [departments, setDepartments] = useState<PublicDepartment[]>([]);

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [mineId, setMineId] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    api
      .get<{ mines: PublicMine[]; departments: PublicDepartment[] }>('/auth/public-mines')
      .then((res) => {
        setMines(res.data.mines);
        setDepartments(res.data.departments);
        if (res.data.mines.length > 0) {
          setMineId(res.data.mines[0].id);
        }
      })
      .catch(() => {});
  }, []);

  const filteredDepts = departments.filter((d) => !mineId || d.mine_id === mineId);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setSubmitting(true);
    try {
      await register({
        email: email.trim(),
        password,
        full_name: fullName.trim(),
        phone: phone.trim() || undefined,
        mine_id: mineId || undefined,
        department_id: departmentId || undefined,
      });
      navigate('/dashboard');
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col bg-surface-canvas">
      <header className="bg-navy-950 text-white border-b-4 border-industrial-orange">
        <div className="mx-auto max-w-6xl px-4 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded bg-industrial-orange text-white">
              <Shield className="h-6 w-6" aria-hidden="true" />
            </div>
            <div>
              <div className="text-lg font-bold tracking-wide">MINEGUARD NEXUS</div>
              <div className="text-xs text-slate-300">Workforce Self-Registration (Worker Role Only)</div>
            </div>
          </div>
          <Link to="/login" className="text-xs font-semibold text-white hover:underline">
            Back to Sign In
          </Link>
        </div>
      </header>

      <main className="flex-1 flex items-center justify-center px-4 py-8">
        <div className="w-full max-w-lg gov-card p-6">
          <div className="flex items-center gap-2 text-navy-950">
            <UserPlus className="h-5 w-5 text-industrial-orange" aria-hidden="true" />
            <h1 className="text-lg font-bold">Register Worker Account</h1>
          </div>
          <p className="mt-1 text-xs text-slate-600">
            Public registration creates a standard Worker account for reporting safety hazards and tracking personal safety records.
          </p>

          {error && (
            <div role="alert" className="mt-4 flex items-start gap-2 rounded border border-red-300 bg-status-critical-bg p-3 text-xs text-status-critical">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div>
              <label htmlFor="reg-name" className="gov-label">
                Full Name <span className="text-status-critical">*</span>
              </label>
              <input
                id="reg-name"
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="e.g. Rajesh Kumar"
                className="gov-input"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="reg-email" className="gov-label">
                  Email Address <span className="text-status-critical">*</span>
                </label>
                <input
                  id="reg-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="gov-input"
                />
              </div>
              <div>
                <label htmlFor="reg-phone" className="gov-label">
                  Contact Number
                </label>
                <input
                  id="reg-phone"
                  type="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  className="gov-input"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="reg-mine" className="gov-label">
                  Assigned Mine
                </label>
                <select
                  id="reg-mine"
                  value={mineId}
                  onChange={(e) => {
                    setMineId(e.target.value);
                    setDepartmentId('');
                  }}
                  className="gov-input"
                >
                  <option value="">Select mine...</option>
                  {mines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.code} — {m.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="reg-dept" className="gov-label">
                  Department
                </label>
                <select
                  id="reg-dept"
                  value={departmentId}
                  onChange={(e) => setDepartmentId(e.target.value)}
                  className="gov-input"
                >
                  <option value="">Select department...</option>
                  {filteredDepts.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="reg-pass" className="gov-label">
                  Password <span className="text-status-critical">*</span>
                </label>
                <input
                  id="reg-pass"
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="gov-input"
                />
              </div>
              <div>
                <label htmlFor="reg-pass2" className="gov-label">
                  Confirm Password <span className="text-status-critical">*</span>
                </label>
                <input
                  id="reg-pass2"
                  type="password"
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="gov-input"
                />
              </div>
            </div>
            <p className="text-[11px] text-slate-600">
              Password policy: minimum 8 characters with uppercase, lowercase, digit, and special character.
            </p>

            <button type="submit" disabled={submitting} className="gov-btn-primary w-full py-2.5">
              {submitting ? 'Creating Account...' : 'Create Worker Account'}
            </button>
          </form>

          <div className="mt-5 border-t border-surface-border pt-4 text-center text-xs text-slate-600">
            Already registered?{' '}
            <Link to="/login" className="font-semibold text-navy-900 hover:underline">
              Sign in here
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
