import { Component, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}
interface State {
  hasError: boolean;
}

/* App-wide safety net: a rendering crash shows a friendly card, never a blank
   screen or a stack trace. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: unknown) {
    console.error("Horizon UI error:", error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center p-6">
          <div className="max-w-md rounded-card border border-line bg-surface p-6 text-center shadow-subtle">
            <div className="mb-2 text-2xl">🛰️</div>
            <h1 className="mb-1 font-display text-lg font-semibold text-ink">
              Something interrupted the console
            </h1>
            <p className="mb-4 text-sm text-ink-soft">
              The interface hit an unexpected error. Reloading usually clears it.
            </p>
            <button
              onClick={() => window.location.reload()}
              className="rounded-input bg-accent px-4 py-2 text-sm font-medium text-white"
            >
              Reload
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
