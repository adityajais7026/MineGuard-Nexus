import React from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, useAuth } from '@/contexts/AuthContext';
import { PortalLayout } from '@/layouts/PortalLayout';
import { AdminPage } from '@/pages/AdminPage';
import { AIMonitoringPage } from '@/pages/AIMonitoringPage';
import { AuditPage } from '@/pages/AuditPage';
import { CompliancePage } from '@/pages/CompliancePage';
import { CorrectiveActionsPage } from '@/pages/CorrectiveActionsPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { EnvironmentalPage } from '@/pages/EnvironmentalPage';
import { IncidentsPage } from '@/pages/IncidentsPage';
import { InspectionsPage } from '@/pages/InspectionsPage';
import { LoginPage } from '@/pages/LoginPage';
import { RegisterPage } from '@/pages/RegisterPage';
import { ReportsPage } from '@/pages/ReportsPage';
import { WorkforcePage } from '@/pages/WorkforcePage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface-canvas text-sm text-slate-600">
        Verifying session...
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
}

function RequirePermission({ permission, children }: { permission: string; children: React.ReactNode }) {
  const { hasPermission } = useAuth();
  if (!hasPermission(permission)) {
    return (
      <div className="gov-card p-6 border-l-4 border-l-status-critical text-sm text-slate-700">
        Access restricted: your current role does not include the <code>{permission}</code> permission.
      </div>
    );
  }
  return <>{children}</>;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />

            <Route
              element={
                <RequireAuth>
                  <PortalLayout />
                </RequireAuth>
              }
            >
              <Route
                path="/dashboard"
                element={
                  <RequirePermission permission="dashboard:view">
                    <DashboardPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/incidents"
                element={
                  <RequirePermission permission="incidents:view">
                    <IncidentsPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/ai-monitoring"
                element={
                  <RequirePermission permission="ai_monitoring:view">
                    <AIMonitoringPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/corrective-actions"
                element={
                  <RequirePermission permission="corrective_actions:view">
                    <CorrectiveActionsPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/inspections"
                element={
                  <RequirePermission permission="inspections:view">
                    <InspectionsPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/environmental"
                element={
                  <RequirePermission permission="environmental:view">
                    <EnvironmentalPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/compliance"
                element={
                  <RequirePermission permission="compliance:view">
                    <CompliancePage />
                  </RequirePermission>
                }
              />
              <Route
                path="/workforce"
                element={
                  <RequirePermission permission="workforce:view">
                    <WorkforcePage />
                  </RequirePermission>
                }
              />
              <Route
                path="/reports"
                element={
                  <RequirePermission permission="reports:view">
                    <ReportsPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/audit"
                element={
                  <RequirePermission permission="audit:view">
                    <AuditPage />
                  </RequirePermission>
                }
              />
              <Route
                path="/admin"
                element={
                  <RequirePermission permission="admin:users">
                    <AdminPage />
                  </RequirePermission>
                }
              />
            </Route>

            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}

export default App;
