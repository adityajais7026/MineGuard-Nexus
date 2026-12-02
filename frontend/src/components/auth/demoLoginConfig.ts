export interface DemoAccountEntry {
  role: string;
  label: string;
  description: string;
  scope: string;
}

export interface DemoConfigResponse {
  enabled: boolean;
  label?: string | null;
  notice?: string | null;
  accounts: DemoAccountEntry[];
}

export const ALLOWED_DEMO_ROLE_ORDER = [
  'mine_manager',
  'safety_officer',
  'environmental_officer',
  'compliance_officer',
  'site_supervisor',
  'worker',
] as const;

export type AllowedDemoRole = (typeof ALLOWED_DEMO_ROLE_ORDER)[number];

const ALLOWED_DEMO_ROLE_SET = new Set<string>(ALLOWED_DEMO_ROLE_ORDER);

export const DEFAULT_DEMO_NOTICE =
  'Demo Environment — You are accessing simulated mining operations data. Changes may be visible to other demo users.';

export const SHARED_DEMO_WARNING =
  'Demo accounts are shared across reviewers — actions performed during a demo session may change shared demo data.';

export function filterAllowedDemoAccounts(accounts: DemoAccountEntry[] | undefined | null): DemoAccountEntry[] {
  if (!Array.isArray(accounts)) return [];
  const byRole = new Map<string, DemoAccountEntry>();
  for (const acc of accounts) {
    if (!acc || typeof acc.role !== 'string') continue;
    const normalizedRole = acc.role.trim().toLowerCase();
    if (normalizedRole === 'super_admin' || !ALLOWED_DEMO_ROLE_SET.has(normalizedRole)) {
      continue;
    }
    if (!byRole.has(normalizedRole)) {
      byRole.set(normalizedRole, { ...acc, role: normalizedRole });
    }
  }
  const ordered: DemoAccountEntry[] = [];
  for (const role of ALLOWED_DEMO_ROLE_ORDER) {
    const match = byRole.get(role);
    if (match) ordered.push(match);
  }
  return ordered;
}
