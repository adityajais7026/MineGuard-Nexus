import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Bell,
  Camera,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileCheck2,
  History,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  RefreshCw,
  Settings,
  Shield,
  Users,
  X,
} from 'lucide-react';
import { api, getAccessToken, getWebSocketUrl } from '@/api/client';
import { useAuth } from '@/contexts/AuthContext';
import { ROLE_LABELS, type NotificationItem } from '@/types';
import { StatusBadge } from '@/components/ui/StatusBadge';

interface NavItem {
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  permission: string;
  group: string;
}

const NAV_ITEMS: NavItem[] = [
  { label: 'Governance Dashboard', to: '/dashboard', icon: LayoutDashboard, permission: 'dashboard:view', group: 'Governance' },
  { label: 'Safety Incidents', to: '/incidents', icon: AlertTriangle, permission: 'incidents:view', group: 'Safety & Operations' },
  { label: 'AI Safety Vision', to: '/ai-monitoring', icon: Camera, permission: 'ai_monitoring:view', group: 'Safety & Operations' },
  { label: 'Corrective Actions', to: '/corrective-actions', icon: ListChecks, permission: 'corrective_actions:view', group: 'Safety & Operations' },
  { label: 'Inspections', to: '/inspections', icon: ClipboardCheck, permission: 'inspections:view', group: 'Safety & Operations' },
  { label: 'Environmental Sensors', to: '/environmental', icon: Activity, permission: 'environmental:view', group: 'Monitoring & Compliance' },
  { label: 'Statutory Compliance', to: '/compliance', icon: FileCheck2, permission: 'compliance:view', group: 'Monitoring & Compliance' },
  { label: 'Workforce Directory', to: '/workforce', icon: Users, permission: 'workforce:view', group: 'Monitoring & Compliance' },
  { label: 'Analytics & Reports', to: '/reports', icon: BarChart3, permission: 'reports:view', group: 'Oversight & Audit' },
  { label: 'Immutable Audit Trail', to: '/audit', icon: History, permission: 'audit:view', group: 'Oversight & Audit' },
  { label: 'System Administration', to: '/admin', icon: Settings, permission: 'admin:users', group: 'Administration' },
];

const ROUTE_TITLES: Record<string, string> = {
  '/dashboard': 'Governance Dashboard',
  '/incidents': 'Incident Management',
  '/ai-monitoring': 'AI-Powered Safety Monitoring',
  '/corrective-actions': 'Corrective Action Tracking',
  '/inspections': 'Safety & Compliance Inspections',
  '/environmental': 'Environmental & Gas Telemetry',
  '/compliance': 'Regulatory Compliance Registry',
  '/workforce': 'Workforce & Safety Records',
  '/reports': 'Operational Analytics & Reports',
  '/audit': 'Audit History Trail',
  '/admin': 'System Administration',
};

const ENTITY_ROUTE_MAP: Record<string, { path: string; permission: string; queryKey?: string }> = {
  incident: { path: '/incidents', permission: 'incidents:view', queryKey: 'incidents' },
  ai_detection_event: { path: '/ai-monitoring', permission: 'ai_monitoring:view', queryKey: 'ai-events' },
  corrective_action: { path: '/corrective-actions', permission: 'corrective_actions:view', queryKey: 'corrective-actions' },
  compliance_record: { path: '/compliance', permission: 'compliance:view', queryKey: 'compliance-records' },
  inspection: { path: '/inspections', permission: 'inspections:view', queryKey: 'inspections' },
  environmental_sensor: { path: '/environmental', permission: 'environmental:view', queryKey: 'env-sensors' },
};

export function PortalLayout() {
  const { user, logout, hasPermission } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifTab, setNotifTab] = useState<'all' | 'unread'>('all');
  const [notifPriority, setNotifPriority] = useState('');
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [wsConnected, setWsConnected] = useState(false);

  const notifMenuRef = useRef<HTMLDivElement | null>(null);

  const visibleNavItems = useMemo(
    () => NAV_ITEMS.filter((item) => hasPermission(item.permission)),
    [hasPermission]
  );

  const groupedNav = useMemo(() => {
    const groups: Record<string, NavItem[]> = {};
    for (const item of visibleNavItems) {
      if (!groups[item.group]) groups[item.group] = [];
      groups[item.group].push(item);
    }
    return Object.entries(groups);
  }, [visibleNavItems]);

  const loadNotifications = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ limit: '40' });
      if (notifTab === 'unread') qs.set('unread_only', 'true');
      if (notifPriority) qs.set('priority', notifPriority);
      const res = await api.get<{ unread_count: number; items: NotificationItem[] }>(
        `/notifications?${qs}`
      );
      setNotifications(res.data.items);
      setUnreadCount(res.data.unread_count);
    } catch {
      // ignore silent polling errors
    }
  }, [notifTab, notifPriority]);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications]);

  // Real-time WebSocket connection with ping keepalive and exponential reconnect backoff
  useEffect(() => {
    let active = true;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    let backoffMs = 3000;

    const connectWs = () => {
      if (!active) return;
      const token = getAccessToken();
      if (!token) return;

      const wsUrl = `${getWebSocketUrl('/ws/notifications')}?token=${encodeURIComponent(token)}`;
      try {
        ws = new WebSocket(wsUrl);
        ws.onopen = () => {
          if (!active) return;
          setWsConnected(true);
          backoffMs = 3000;
          pingTimer = window.setInterval(() => {
            if (ws && ws.readyState === WebSocket.OPEN) {
              ws.send('ping');
            }
          }, 25000);
        };
        ws.onmessage = (event) => {
          try {
            const msg = JSON.parse(event.data);
            if (msg?.type === 'notification' && msg.data) {
              const incoming = msg.data as NotificationItem;
              setNotifications((prev) => {
                if (prev.some((n) => n.id === incoming.id)) return prev;
                return [incoming, ...prev].slice(0, 40);
              });
              setUnreadCount((c) => c + 1);
              void qc.invalidateQueries({ queryKey: ['dashboard-overview'] });
              const target = incoming.entity_type ? ENTITY_ROUTE_MAP[incoming.entity_type] : undefined;
              if (target?.queryKey) {
                void qc.invalidateQueries({ queryKey: [target.queryKey] });
              }
            }
          } catch {
            // ignore malformed payload
          }
        };
        ws.onclose = (ev) => {
          if (pingTimer !== null) {
            window.clearInterval(pingTimer);
            pingTimer = null;
          }
          if (!active) return;
          setWsConnected(false);
          // Do not spin-reconnect on explicit auth rejection (4001/4003)
          if (ev.code === 4001 || ev.code === 4003) return;
          reconnectTimer = window.setTimeout(() => {
            backoffMs = Math.min(30000, backoffMs * 2);
            connectWs();
          }, backoffMs);
        };
        ws.onerror = () => {
          setWsConnected(false);
        };
      } catch {
        setWsConnected(false);
      }
    };

    connectWs();

    return () => {
      active = false;
      if (pingTimer !== null) window.clearInterval(pingTimer);
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
    };
  }, [qc, user?.id]);

  // Close notification drawer on outside click or Escape key
  useEffect(() => {
    if (!notifOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (notifMenuRef.current && !notifMenuRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNotifOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, [notifOpen]);

  const markRead = async (id: string) => {
    try {
      await api.post(`/notifications/${id}/read`);
      setNotifications((prev) => {
        const updated = prev.map((n) => (n.id === id ? { ...n, is_read: true } : n));
        return notifTab === 'unread' ? updated.filter((n) => !n.is_read) : updated;
      });
      setUnreadCount((c) => Math.max(0, c - 1));
    } catch {
      // ignore transient error
    }
  };

  const markAllRead = async () => {
    try {
      await api.post('/notifications/read-all');
      setNotifications((prev) =>
        notifTab === 'unread' ? [] : prev.map((n) => ({ ...n, is_read: true }))
      );
      setUnreadCount(0);
    } catch {
      // ignore transient error
    }
  };

  const handleOpenNotificationTarget = async (n: NotificationItem) => {
    if (!n.is_read) {
      await markRead(n.id);
    }
    const target = n.entity_type ? ENTITY_ROUTE_MAP[n.entity_type] : undefined;
    if (target && hasPermission(target.permission)) {
      setNotifOpen(false);
      navigate(target.path);
    }
  };

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const currentTitle = ROUTE_TITLES[location.pathname] || 'Portal Workspace';
  const primaryRole = user?.roles[0] ? ROLE_LABELS[user.roles[0]] || user.roles[0] : 'Authorized User';

  const SidebarContent = (
    <div className="flex h-full flex-col bg-navy-950 text-slate-100">
      <div className="flex h-16 items-center justify-between border-b border-navy-800 px-4">
        <Link to="/dashboard" className="flex items-center gap-2.5 overflow-hidden">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded bg-industrial-orange text-white">
            <Shield className="h-5 w-5" aria-hidden="true" />
          </div>
          {!sidebarCollapsed && (
            <div className="min-w-0">
              <div className="truncate text-sm font-bold tracking-wide text-white">MINEGUARD NEXUS</div>
              <div className="truncate text-[10px] font-medium uppercase tracking-wider text-slate-300">
                Coal Mine Governance
              </div>
            </div>
          )}
        </Link>
        <button
          type="button"
          onClick={() => setSidebarCollapsed((c) => !c)}
          aria-label={sidebarCollapsed ? 'Expand navigation sidebar' : 'Collapse navigation sidebar'}
          className="hidden rounded p-1 text-slate-300 hover:bg-navy-800 hover:text-white lg:inline-flex"
        >
          {sidebarCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
        </button>
      </div>

      <nav aria-label="Primary Navigation" className="flex-1 space-y-5 overflow-y-auto px-2.5 py-4">
        {groupedNav.map(([group, items]) => (
          <div key={group}>
            {!sidebarCollapsed && (
              <div className="mb-1.5 px-2.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                {group}
              </div>
            )}
            <ul className="space-y-1">
              {items.map((item) => {
                const Icon = item.icon;
                const active = location.pathname === item.to;
                return (
                  <li key={item.to}>
                    <Link
                      to={item.to}
                      onClick={() => setMobileMenuOpen(false)}
                      title={sidebarCollapsed ? item.label : undefined}
                      className={`flex items-center gap-3 rounded px-2.5 py-2 text-sm font-medium transition-colors ${
                        active
                          ? 'border-l-4 border-industrial-orange bg-navy-800 text-white'
                          : 'text-slate-300 hover:bg-navy-900 hover:text-white'
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {!sidebarCollapsed && (
        <div className="border-t border-navy-800 px-4 py-3 text-xs text-slate-300">
          <div className="font-semibold text-white">{user?.mine_name || 'Global Command Scope'}</div>
          <div className="mt-0.5 text-[11px] text-slate-400">Role: {primaryRole}</div>
        </div>
      )}
    </div>
  );

  return (
    <div className="flex min-h-screen bg-surface-canvas text-slate-900">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-navy-900 focus:px-3 focus:py-2 focus:text-sm focus:text-white"
      >
        Skip to main content
      </a>

      {/* Desktop Sidebar */}
      <aside
        className={`hidden shrink-0 border-r border-navy-900 transition-all duration-150 lg:block ${
          sidebarCollapsed ? 'w-16' : 'w-64'
        }`}
      >
        {SidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <div className="fixed inset-0 bg-slate-900/60" onClick={() => setMobileMenuOpen(false)} />
          <aside className="relative z-10 w-64 max-w-[80vw]">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              aria-label="Close navigation menu"
              className="absolute right-2 top-3 rounded p-1 text-slate-300 hover:bg-navy-800 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
            {SidebarContent}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Utility Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 bg-navy-900 px-4 py-1 text-[11px] text-slate-200">
          <span>MineGuard Nexus — Intelligence. Accountability. Safer Mining.</span>
          <span className="flex items-center gap-2 text-slate-300">
            {(user?.email?.endsWith('@mineguard.demo') ||
              user?.email?.endsWith('@demo.mineguard.example.com') ||
              user?.mine_name?.includes('[DEMO]') ||
              user?.employee_code?.startsWith('DEMO-EMP-')) && (
              <span className="rounded border border-amber-400/70 bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-amber-200">
                Demo Account
              </span>
            )}
            <span>Authorized Personnel Portal | {user?.employee_code || 'STAFF'}</span>
          </span>
        </div>

        {/* Main Header */}
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-surface-border bg-white px-4 lg:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation menu"
              className="rounded border border-surface-border p-1.5 text-slate-700 hover:bg-slate-50 lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-slate-500">
              <Link to="/dashboard" className="font-medium hover:text-navy-900">
                MineGuard Nexus
              </Link>
              <span aria-hidden="true">/</span>
              <span className="truncate font-semibold text-navy-900">{currentTitle}</span>
            </nav>
          </div>

          <div className="flex items-center gap-3">
            {/* Notification Centre */}
            <div className="relative" ref={notifMenuRef}>
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                aria-expanded={notifOpen}
                aria-label={`Notifications (${unreadCount} unread)`}
                className="relative rounded border border-surface-border bg-white p-2 text-slate-700 hover:bg-slate-50"
              >
                <Bell className="h-4 w-4" aria-hidden="true" />
                {unreadCount > 0 && (
                  <span className="absolute -right-1.5 -top-1.5 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-industrial-orange px-1 text-[10px] font-bold text-white">
                    {unreadCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div
                  role="region"
                  aria-label="Notification Centre"
                  className="absolute right-0 z-40 mt-2 w-80 rounded border border-surface-border bg-white shadow-lg sm:w-96"
                >
                  <div className="flex items-center justify-between border-b border-surface-border bg-navy-50 px-3.5 py-2.5">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold uppercase tracking-wide text-navy-950">
                        Notification Centre
                      </span>
                      <span
                        title={wsConnected ? 'Real-time WebSocket stream active' : 'Standard refresh mode'}
                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          wsConnected
                            ? 'bg-emerald-100 text-status-compliant'
                            : 'bg-slate-200 text-slate-600'
                        }`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            wsConnected ? 'bg-status-compliant' : 'bg-slate-500'
                          }`}
                        />
                        {wsConnected ? 'Live' : 'Sync'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void loadNotifications()}
                        aria-label="Refresh notifications"
                        className="rounded p-1 text-slate-600 hover:bg-slate-200/70 hover:text-navy-900"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                      </button>
                      {unreadCount > 0 && (
                        <button
                          type="button"
                          onClick={() => void markAllRead()}
                          className="inline-flex items-center gap-1 text-xs font-medium text-navy-700 hover:underline"
                        >
                          <CheckCheck className="h-3.5 w-3.5" />
                          Mark all read
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Filter Controls */}
                  <div className="flex items-center justify-between gap-2 border-b border-surface-border bg-slate-50 px-3 py-1.5 text-[11px]">
                    <div className="inline-flex rounded border border-surface-border bg-white p-0.5">
                      <button
                        type="button"
                        onClick={() => setNotifTab('all')}
                        className={`rounded px-2 py-0.5 font-medium ${
                          notifTab === 'all' ? 'bg-navy-900 text-white' : 'text-slate-600'
                        }`}
                      >
                        All
                      </button>
                      <button
                        type="button"
                        onClick={() => setNotifTab('unread')}
                        className={`rounded px-2 py-0.5 font-medium ${
                          notifTab === 'unread' ? 'bg-navy-900 text-white' : 'text-slate-600'
                        }`}
                      >
                        Unread ({unreadCount})
                      </button>
                    </div>
                    <select
                      aria-label="Filter notifications by priority"
                      value={notifPriority}
                      onChange={(e) => setNotifPriority(e.target.value)}
                      className="rounded border border-surface-border bg-white px-2 py-0.5 text-[11px] text-slate-700"
                    >
                      <option value="">All Priorities</option>
                      <option value="critical">Critical</option>
                      <option value="high">High</option>
                      <option value="medium">Medium</option>
                    </select>
                  </div>

                  <div className="max-h-80 divide-y divide-surface-border overflow-y-auto">
                    {notifications.length === 0 ? (
                      <p className="p-4 text-center text-xs text-slate-500">
                        {notifTab === 'unread'
                          ? 'No unread notifications.'
                          : 'No notifications recorded.'}
                      </p>
                    ) : (
                      notifications.map((n) => {
                        const target = n.entity_type ? ENTITY_ROUTE_MAP[n.entity_type] : undefined;
                        const canOpenTarget = Boolean(target && hasPermission(target.permission));
                        return (
                          <div
                            key={n.id}
                            className={`p-3 text-xs ${n.is_read ? 'bg-white' : 'bg-navy-50/60'}`}
                          >
                            <div className="flex items-start justify-between gap-2">
                              <span className="font-semibold text-slate-900">{n.title}</span>
                              <StatusBadge value={n.priority} />
                            </div>
                            <p className="mt-1 text-slate-600">{n.message}</p>
                            <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                              <span>{new Date(n.created_at).toLocaleString('en-IN')}</span>
                              <div className="flex items-center gap-2.5">
                                {canOpenTarget && (
                                  <button
                                    type="button"
                                    onClick={() => void handleOpenNotificationTarget(n)}
                                    className="inline-flex items-center gap-0.5 font-semibold text-navy-800 hover:underline"
                                  >
                                    Open
                                    <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                                  </button>
                                )}
                                {!n.is_read && (
                                  <button
                                    type="button"
                                    onClick={() => void markRead(n.id)}
                                    className="font-semibold text-slate-600 hover:text-navy-900 hover:underline"
                                  >
                                    Mark read
                                  </button>
                                )}
                              </div>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* User Account Summary & Logout */}
            <div className="hidden items-center gap-2.5 border-l border-surface-border pl-3 sm:flex">
              <div className="text-right">
                <div className="text-xs font-semibold text-slate-900">{user?.full_name}</div>
                <div className="text-[11px] text-slate-600">{primaryRole}</div>
              </div>
              <button
                type="button"
                onClick={handleLogout}
                title="Sign out of MineGuard Nexus"
                className="gov-btn-secondary px-2.5 py-1.5 text-xs"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Sign Out</span>
              </button>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              aria-label="Sign out"
              className="rounded border border-surface-border p-2 text-slate-700 sm:hidden"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Main Workspace */}
        <main id="main-content" className="flex-1 p-4 lg:p-6">
          <Outlet />
        </main>

        {/* Government-Enterprise Footer */}
        <footer className="border-t border-surface-border bg-white px-4 py-3 text-xs text-slate-600 lg:px-6">
          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <span>
              <strong>MineGuard Nexus</strong> — AI-Based Smart Governance & Compliance Monitoring Platform (Academic & Industrial MVP)
            </span>
            <span>
              Note: Reference UX inspired by UX4G / GIGW 3.0 accessibility standards; not an official government portal.
            </span>
          </div>
        </footer>
      </div>
    </div>
  );
}
