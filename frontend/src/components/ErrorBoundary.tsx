import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';

interface ErrorBoundaryState {
  hasError: boolean;
}

export class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error('[MineGuard Nexus] Unhandled interface error:', error, info.componentStack);
  }

  private handleReload = () => {
    window.location.reload();
  };

  private handleGoHome = () => {
    this.setState({ hasError: false });
    window.location.assign('/dashboard');
  };

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="flex min-h-screen items-center justify-center bg-surface-canvas p-6"
        >
          <div className="gov-card w-full max-w-lg border-t-4 border-t-status-critical p-6 space-y-4">
            <div className="flex items-start gap-3">
              <AlertTriangle
                className="mt-0.5 h-6 w-6 shrink-0 text-status-critical"
                aria-hidden="true"
              />
              <div>
                <h1 className="text-base font-bold text-navy-950">
                  Unexpected Interface Error
                </h1>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                  MineGuard Nexus encountered an unexpected rendering issue on this view. Your
                  backend records and audit trail remain safe. Please reload the portal or return
                  to the Governance Dashboard.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 border-t border-surface-border pt-3">
              <button
                type="button"
                onClick={this.handleReload}
                className="gov-btn-primary text-xs"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                Reload Portal
              </button>
              <button
                type="button"
                onClick={this.handleGoHome}
                className="gov-btn-secondary text-xs"
              >
                Return to Dashboard
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
