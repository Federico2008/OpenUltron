import { Component, type ErrorInfo, type ReactNode } from 'react';

/** A bug in the page shows a way out instead of an empty window. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[ultron] page error:', error, info);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="crash" role="alert">
        <h1>Qualcosa si è rotto nella finestra</h1>
        <p>{this.state.error.message}</p>
        <button onClick={() => location.reload()}>Ricarica</button>
      </div>
    );
  }
}
