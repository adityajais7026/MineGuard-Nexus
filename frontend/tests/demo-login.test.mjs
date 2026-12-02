import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';

const FRONTEND_ROOT = path.resolve(import.meta.dirname, '..');
const SRC_ROOT = path.join(FRONTEND_ROOT, 'src');
const CACHE_ROOT = path.join(FRONTEND_ROOT, 'node_modules', '.cache');

const SIX_DEMO_ACCOUNTS = [
  {
    role: 'mine_manager',
    label: 'Mine Manager',
    description: 'Oversee mine-wide KPIs, approvals, escalations, and departmental governance.',
    scope: 'Dhanbad Underground Colliery (DEMO-DHN-001)',
  },
  {
    role: 'safety_officer',
    label: 'Safety Officer',
    description: 'Review AI safety vision alerts, investigate incidents, and verify safety fixes.',
    scope: 'Dhanbad Underground Colliery (DEMO-DHN-001)',
  },
  {
    role: 'environmental_officer',
    label: 'Environmental Officer',
    description: 'Monitor gas & dust telemetry, acknowledge threshold breaches, and manage limits.',
    scope: 'Dhanbad Underground Colliery (DEMO-DHN-001)',
  },
  {
    role: 'compliance_officer',
    label: 'Compliance Officer',
    description: 'Track statutory filings, schedule inspections, and review compliance evidence.',
    scope: 'Dhanbad Underground Colliery (DEMO-DHN-001)',
  },
  {
    role: 'site_supervisor',
    label: 'Site Supervisor',
    description: 'Triage worker hazards, conduct zone inspections, and submit task evidence.',
    scope: 'Dhanbad Underground Colliery (DEMO-DHN-001)',
  },
  {
    role: 'worker',
    label: 'Worker',
    description: 'Report field hazards, track personal safety reports, and complete assigned tasks.',
    scope: 'Dhanbad Underground Colliery (DEMO-DHN-001)',
  },
];

async function importVirtualModule(sourceCode) {
  await fs.mkdir(CACHE_ROOT, { recursive: true });
  const tmpDir = await fs.mkdtemp(path.join(CACHE_ROOT, 'mg-demo-login-test-'));
  const outfile = path.join(tmpDir, 'bundle.mjs');
  await build({
    stdin: {
      contents: sourceCode,
      resolveDir: SRC_ROOT,
      loader: 'tsx',
    },
    bundle: true,
    format: 'esm',
    platform: 'node',
    jsx: 'automatic',
    outfile,
    alias: { '@': SRC_ROOT },
    external: ['react', 'react-dom', 'react-router-dom', 'lucide-react', 'axios'],
    define: {
      'import.meta.env.VITE_API_BASE_URL': JSON.stringify('/api/v1'),
    },
  });
  const mod = await import(pathToFileURL(outfile).href);
  return {
    mod,
    cleanup: () => fs.rm(tmpDir, { recursive: true, force: true }),
  };
}

async function importTsModule(relEntryFromSrc) {
  return importVirtualModule(`export * from ${JSON.stringify('./' + relEntryFromSrc)};`);
}

test('DemoLoginPanel stays hidden when feature flag is disabled or accounts are empty', async () => {
  const { mod, cleanup } = await importTsModule('components/auth/DemoLoginPanel.tsx');
  try {
    const { DemoLoginPanel } = mod;
    const baseProps = {
      loadingRole: null,
      disabled: false,
      error: null,
      feedback: null,
      onSelectRole: () => {},
    };

    assert.equal(renderToStaticMarkup(React.createElement(DemoLoginPanel, { ...baseProps, config: null })), '');
    assert.equal(
      renderToStaticMarkup(
        React.createElement(DemoLoginPanel, {
          ...baseProps,
          config: { enabled: false, label: null, notice: null, accounts: [] },
        }),
      ),
      '',
    );
    assert.equal(
      renderToStaticMarkup(
        React.createElement(DemoLoginPanel, {
          ...baseProps,
          config: { enabled: false, label: 'DEMO ENVIRONMENT', notice: 'Notice', accounts: SIX_DEMO_ACCOUNTS },
        }),
      ),
      '',
    );
    assert.equal(
      renderToStaticMarkup(
        React.createElement(DemoLoginPanel, {
          ...baseProps,
          config: { enabled: true, label: 'DEMO ENVIRONMENT', notice: 'Notice', accounts: [] },
        }),
      ),
      '',
    );
  } finally {
    await cleanup();
  }
});

test('DemoLoginPanel renders all six non-admin role buttons and shared-account warning when enabled', async () => {
  const { mod, cleanup } = await importTsModule('components/auth/DemoLoginPanel.tsx');
  try {
    const { DemoLoginPanel } = mod;
    const html = renderToStaticMarkup(
      React.createElement(DemoLoginPanel, {
        config: {
          enabled: true,
          label: 'DEMO ENVIRONMENT',
          notice:
            'Demo Environment — You are accessing simulated mining operations data. Changes may be visible to other demo users.',
          accounts: SIX_DEMO_ACCOUNTS,
        },
        loadingRole: null,
        disabled: false,
        error: null,
        feedback: null,
        onSelectRole: () => {},
      }),
    );

    assert.match(html, /Try Demo Account/);
    assert.match(html, /DEMO ENVIRONMENT/);
    assert.match(html, /Demo accounts are shared/i);
    assert.match(html, /may change shared demo data/i);

    for (const acc of SIX_DEMO_ACCOUNTS) {
      assert.ok(html.includes(`data-demo-role="${acc.role}"`), `Missing card for ${acc.role}`);
      assert.ok(html.includes(`data-demo-login-btn="${acc.role}"`), `Missing button for ${acc.role}`);
      assert.ok(html.includes(`Login as ${acc.label}`), `Missing label for ${acc.label}`);
    }

    assert.ok(!html.includes('data-demo-role="super_admin"'));
    assert.ok(!html.includes('Login as Super Admin'));
    assert.ok(!html.includes('@mineguard.demo'));
  } finally {
    await cleanup();
  }
});

test('filterAllowedDemoAccounts and DemoLoginPanel strictly strip super_admin and unknown roles', async () => {
  const [{ mod: cfgMod, cleanup: cleanCfg }, { mod: panelMod, cleanup: cleanPanel }] = await Promise.all([
    importTsModule('components/auth/demoLoginConfig.ts'),
    importTsModule('components/auth/DemoLoginPanel.tsx'),
  ]);
  try {
    const injected = [
      { role: 'super_admin', label: 'Super Admin', description: 'Should never render', scope: 'All' },
      { role: 'SUPER_ADMIN', label: 'Super Admin Caps', description: 'Should never render', scope: 'All' },
      { role: 'non_demo_role', label: 'Non Demo', description: 'Should never render', scope: 'Real' },
      SIX_DEMO_ACCOUNTS[5],
      SIX_DEMO_ACCOUNTS[0],
      SIX_DEMO_ACCOUNTS[0], // duplicate
    ];

    const filtered = cfgMod.filterAllowedDemoAccounts(injected);
    assert.deepEqual(
      filtered.map((a) => a.role),
      ['mine_manager', 'worker'],
    );

    const html = renderToStaticMarkup(
      React.createElement(panelMod.DemoLoginPanel, {
        config: { enabled: true, label: 'DEMO ENVIRONMENT', notice: null, accounts: injected },
        loadingRole: null,
        disabled: false,
        error: null,
        feedback: null,
        onSelectRole: () => {},
      }),
    );

    assert.ok(html.includes('data-demo-login-btn="mine_manager"'));
    assert.ok(html.includes('data-demo-login-btn="worker"'));
    assert.ok(!html.includes('super_admin'));
    assert.ok(!html.includes('non_demo_role'));
    assert.ok(!html.includes('Login as Super Admin'));
  } finally {
    await Promise.all([cleanCfg(), cleanPanel()]);
  }
});

test('DemoLoginPanel renders loading and error states clearly', async () => {
  const { mod, cleanup } = await importTsModule('components/auth/DemoLoginPanel.tsx');
  try {
    const { DemoLoginPanel } = mod;

    const loadingHtml = renderToStaticMarkup(
      React.createElement(DemoLoginPanel, {
        config: { enabled: true, label: 'DEMO ENVIRONMENT', notice: null, accounts: SIX_DEMO_ACCOUNTS },
        loadingRole: 'safety_officer',
        disabled: true,
        error: null,
        feedback: 'Authenticating as Safety Officer...',
        onSelectRole: () => {},
      }),
    );
    assert.match(loadingHtml, /Signing in\.\.\./);
    assert.match(loadingHtml, /aria-busy="true"/);
    assert.match(loadingHtml, /role="status"/);
    assert.match(loadingHtml, /Authenticating as Safety Officer/);

    const errorHtml = renderToStaticMarkup(
      React.createElement(DemoLoginPanel, {
        config: { enabled: true, label: 'DEMO ENVIRONMENT', notice: null, accounts: SIX_DEMO_ACCOUNTS },
        loadingRole: null,
        disabled: false,
        error: 'Unable to sign in as Mine Manager: Public demonstration login is disabled in this environment.',
        feedback: 'Stale feedback should not appear alongside error',
        onSelectRole: () => {},
      }),
    );
    assert.match(errorHtml, /role="alert"/);
    assert.match(errorHtml, /Public demonstration login is disabled/);
    assert.doesNotMatch(errorHtml, /Stale feedback/);
  } finally {
    await cleanup();
  }
});

test('LoginPage preserves email/password login, worker registration, and hides demo cards by default', async () => {
  const { mod, cleanup } = await importVirtualModule(`
    export { LoginPage } from '@/pages/LoginPage';
    export { AuthProvider } from '@/contexts/AuthContext';
  `);
  try {
    // Minimal storage stub for SSR render
    globalThis.localStorage = {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
    };
    const html = renderToStaticMarkup(
      React.createElement(
        mod.AuthProvider,
        null,
        React.createElement(
          MemoryRouter,
          { initialEntries: ['/login'] },
          React.createElement(mod.LoginPage),
        ),
      ),
    );

    assert.match(html, /id="login-email"/);
    assert.match(html, /id="login-password"/);
    assert.match(html, /Sign In/);
    assert.match(html, /href="\/register"/);
    assert.match(html, /Register Worker Account/);
    // Fail-closed: cards are NOT rendered until /auth/demo-config returns enabled=true
    assert.doesNotMatch(html, /Try Demo Account/);
    assert.doesNotMatch(html, /data-demo-login-btn=/);
  } finally {
    delete globalThis.localStorage;
    await cleanup();
  }
});

test('Frontend auth files contain no demo emails, passwords, tokens, or Super Admin demo login', async () => {
  const files = [
    path.join(SRC_ROOT, 'pages', 'LoginPage.tsx'),
    path.join(SRC_ROOT, 'components', 'auth', 'DemoLoginPanel.tsx'),
    path.join(SRC_ROOT, 'components', 'auth', 'demoLoginConfig.ts'),
    path.join(SRC_ROOT, 'contexts', 'AuthContext.tsx'),
  ];
  for (const filePath of files) {
    const content = await fs.readFile(filePath, 'utf8');
    assert.doesNotMatch(content, /@mineguard\.demo/i, `Demo email found in ${path.basename(filePath)}`);
    assert.doesNotMatch(content, /eyJ[A-Za-z0-9_-]{10,}\./, `Hardcoded JWT found in ${path.basename(filePath)}`);
    assert.doesNotMatch(content, /DemoPass|MineGuard!|password\s*[:=]\s*['"][^'"]+['"]/i, `Hardcoded password in ${path.basename(filePath)}`);
    assert.doesNotMatch(content, /Login as Super Admin/i, `Super Admin demo button in ${path.basename(filePath)}`);
  }
});
