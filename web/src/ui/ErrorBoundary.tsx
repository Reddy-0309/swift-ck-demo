import { Component, type ErrorInfo, type ReactNode } from "react";

interface State {
  failed: boolean;
}

/** Catches a crash in any screen so people see a way forward instead of a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Screen crashed", error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="crash" id="main">
        <h1>Something went wrong</h1>
        <p>This screen could not be shown. Your work so far is saved. Reload to try again, or go back to the start.</p>
        <div className="row" style={{ gap: 8, justifyContent: "center" }}>
          <button type="button" className="btn" onClick={() => window.location.reload()}>
            Reload
          </button>
          <a className="btn btn-secondary" href="/">
            Go to start
          </a>
        </div>
      </main>
    );
  }
}
