import { RotateCcw, TriangleAlert } from 'lucide-react'
import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'
import { Tip } from './Tooltip'

type State = { error: Error | null }

/**
 * Catches render errors in a page so one broken screen shows a recovery card instead of blanking the
 * whole app. Layout keys it by route, so navigating elsewhere clears the error.
 */
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Page crashed:', error, info.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    // After a new deploy, lazily loaded page files from the old build no longer exist.
    const staleBuild = /dynamically imported module|Importing a module script failed|Failed to fetch/i.test(error.message)
    return (
      <div role="alert" className="mx-auto mt-10 max-w-lg rounded-2xl border border-line bg-panel p-8 text-center">
        <div className="mx-auto mb-4 grid size-12 place-items-center rounded-full bg-danger/12 text-danger">
          <TriangleAlert className="size-6" />
        </div>
        <h2 className="display text-2xl font-semibold">
          {staleBuild ? 'A new version is available' : 'This page ran into a problem'}
        </h2>
        <p className="mt-2 text-sm text-muted">
          {staleBuild
            ? 'The app was updated while this tab was open. Reload to get the latest version.'
            : 'Your saved work is safe. Try again, or reload the app if it keeps happening.'}
        </p>
        {!staleBuild && <p className="mt-3 break-words font-mono text-[0.6875rem] text-faint">{error.message}</p>}
        <div className="mt-6 flex justify-center gap-2">
          {!staleBuild && (
            <Tip tip={{ title: 'Try again', description: 'Reset this view and re-render the page.' }}>
              <button
                onClick={() => this.setState({ error: null })}
                className="inline-flex h-10 items-center gap-2 rounded-lg border border-line bg-panel px-4 font-condensed text-[0.9375rem] font-semibold hover:bg-panel-2"
              >
                Try again
              </button>
            </Tip>
          )}
          <Tip tip={{ title: 'Reload app', description: 'Refresh the browser tab to load a clean app state.' }}>
            <button
              onClick={() => window.location.reload()}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-accent px-4 font-condensed text-[0.9375rem] font-semibold text-on-accent hover:bg-accent-hover"
            >
              <RotateCcw className="size-4" /> Reload app
            </button>
          </Tip>
        </div>
      </div>
    )
  }
}
