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

export interface DemoConfigFetchOptions {
  maxAttempts?: number;
  retryDelayMs?: number;
  isActive?: () => boolean;
  onRetry?: (attempt: number, maxAttempts: number) => void;
  sleep?: (ms: number) => Promise<void>;
}

function isRetryableDemoConfigError(err: unknown): boolean {
  if (typeof err === 'object' && err !== null && 'response' in err) {
    const status = (err as { response?: { status?: number } }).response?.status;
    if (typeof status === 'number') {
      // Do not retry explicit 4xx client/auth denials; retry transient 5xx / gateway cold-start errors
      return status >= 500 || status === 408 || status === 429;
    }
  }
  return true;
}

export async function fetchDemoConfigWithRetry(
  fetcher: () => Promise<DemoConfigResponse | null | undefined>,
  options: DemoConfigFetchOptions = {}
): Promise<DemoConfigResponse | null> {
  const maxAttempts = Math.max(1, options.maxAttempts ?? 3);
  const retryDelayMs = Math.max(0, options.retryDelayMs ?? 2500);
  const isActive = options.isActive ?? (() => true);
  const sleep =
    options.sleep ??
    ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    if (!isActive()) return null;
    try {
      const data = await fetcher();
      const allowedAccounts = filterAllowedDemoAccounts(data?.accounts);
      if (data?.enabled && allowedAccounts.length > 0) {
        return { ...data, accounts: allowedAccounts };
      }
      // Explicit enabled=false or empty accounts: fail closed immediately without retrying
      return null;
    } catch (err) {
      if (!isActive() || attempt >= maxAttempts || !isRetryableDemoConfigError(err)) {
        return null;
      }
      options.onRetry?.(attempt + 1, maxAttempts);
      await sleep(retryDelayMs * attempt);
    }
  }
  return null;
}
