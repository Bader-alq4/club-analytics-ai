import { useCallback, useEffect, useState } from 'react'
import './App.css'
import Ask from './Ask'
import Dashboard from './Dashboard'
import Upload from './Upload'
import { AlertIcon, LogoMark } from './Icons'

interface CurrentUser {
  email: string
  role: 'owner' | 'director'
}

type View = 'dashboard' | 'upload' | 'ask'

/** The tab and season live in the address bar, so a refresh or bookmark keeps your place. */
function readLocation(): { view: View; season: string | null } {
  const params = new URLSearchParams(window.location.search)
  return {
    view: params.get('view') === 'import' ? 'upload' : params.get('view') === 'ask' ? 'ask' : 'dashboard',
    season: params.get('season'),
  }
}

function writeLocation(view: View, season: string | null, replace = false) {
  const params = new URLSearchParams()
  if (view === 'upload') params.set('view', 'import')
  else if (view === 'ask') params.set('view', 'ask')
  else if (season) params.set('season', season)
  const query = params.toString()
  const url = `${window.location.pathname}${query ? `?${query}` : ''}`
  if (url === `${window.location.pathname}${window.location.search}`) return
  if (replace) window.history.replaceState(null, '', url)
  else window.history.pushState(null, '', url)
}

function SignIn({ interrupted }: { interrupted: boolean }) {
  return (
    <main className="signin">
      <div className="signin-card">
        <div className="brand brand-large">
          <LogoMark />
          <span>Next Up Intelligence</span>
        </div>
        <p className="signin-lede">
          Enrollment and returning-player numbers for club leadership, built from TeamSnap
          registrations. Invited accounts only.
        </p>
        {interrupted && (
          <p className="notice notice-warning" role="status">
            <AlertIcon className="notice-icon" />
            <span>
              That sign-in didn't finish. It may have been started in another tab or clicked
              twice, so please try again.
            </span>
          </p>
        )}
        <a className="button button-primary button-block" href="/api/auth/login">
          Sign in with Google
        </a>
      </div>
    </main>
  )
}

function App() {
  const [user, setUser] = useState<CurrentUser | null>(null)
  const [checked, setChecked] = useState(false)
  const [loginInterrupted] = useState(
    () => new URLSearchParams(window.location.search).get('login_error') === 'interrupted',
  )
  const [view, setView] = useState<View>(() => readLocation().view)
  const [requestedSeason, setRequestedSeason] = useState<string | null>(() => readLocation().season)
  const [seasons, setSeasons] = useState<string[] | null>(null)
  const [seasonsError, setSeasonsError] = useState(false)
  const [seasonsAttempt, setSeasonsAttempt] = useState(0)

  useEffect(() => {
    if (loginInterrupted) window.history.replaceState(null, '', window.location.pathname)
    fetch('/api/auth/me')
      .then((res) => (res.ok ? res.json() : null))
      .then(setUser)
      .finally(() => setChecked(true))
  }, [loginInterrupted])

  // Seasons are re-read every time the dashboard or Ask opens, so a season added by an
  // import shows up (Ask uses them for its suggested questions).
  useEffect(() => {
    if (!user || view === 'upload') return
    let live = true
    fetch('/api/seasons')
      .then((res) => {
        if (!res.ok) throw new Error(String(res.status))
        return res.json()
      })
      .then((data: string[]) => {
        if (!live) return
        // The API lists seasons oldest first; show newest first.
        setSeasons([...data].reverse())
        setSeasonsError(false)
      })
      .catch(() => {
        if (live) setSeasonsError(true)
      })
    return () => {
      live = false
    }
  }, [user, view, seasonsAttempt])

  useEffect(() => {
    function onPopState() {
      const location = readLocation()
      setView(location.view)
      setRequestedSeason(location.season)
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // Open on the season in the address bar if it exists, otherwise the latest one.
  const selectedSeason =
    seasons && seasons.length > 0
      ? requestedSeason && seasons.includes(requestedSeason)
        ? requestedSeason
        : seasons[0]
      : null

  useEffect(() => {
    if (view === 'dashboard' && selectedSeason) writeLocation('dashboard', selectedSeason, true)
  }, [view, selectedSeason])

  const canImport = user?.role === 'owner'
  const activeView: View = view === 'upload' ? (canImport ? 'upload' : 'dashboard') : view

  const goTo = useCallback((next: View, season?: string) => {
    if (season) setRequestedSeason(season)
    setView(next)
    writeLocation(next, season ?? null)
  }, [])

  function chooseSeason(season: string) {
    setRequestedSeason(season)
    writeLocation('dashboard', season)
  }

  function handleLogout() {
    fetch('/api/auth/logout').then(() => setUser(null))
  }

  if (!checked) {
    return (
      <main className="boot" aria-busy="true">
        <span className="visually-hidden">Loading…</span>
      </main>
    )
  }

  if (!user) return <SignIn interrupted={loginInterrupted} />

  return (
    <div className="app">
      <header className="app-header">
        <div className="app-header-inner">
          <div className="brand">
            <LogoMark />
            <span>Next Up Intelligence</span>
          </div>

          <nav className="tabs" aria-label="Sections">
            <button
              type="button"
              className="tab"
              aria-current={activeView === 'dashboard' ? 'page' : undefined}
              onClick={() => goTo('dashboard', selectedSeason ?? undefined)}
            >
              Dashboard
            </button>
            <button
              type="button"
              className="tab"
              aria-current={activeView === 'ask' ? 'page' : undefined}
              onClick={() => goTo('ask')}
            >
              Ask
            </button>
            {canImport && (
              <button
                type="button"
                className="tab"
                aria-current={activeView === 'upload' ? 'page' : undefined}
                onClick={() => goTo('upload')}
              >
                Import
              </button>
            )}
          </nav>

          <div className="header-tools">
            {activeView === 'dashboard' && seasons && seasons.length > 0 && selectedSeason && (
              <label className="season-picker">
                <span>Season</span>
                <select value={selectedSeason} onChange={(e) => chooseSeason(e.target.value)}>
                  {seasons.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="account">
              <span className="account-email">{user.email}</span>
              <button type="button" className="button button-quiet button-small" onClick={handleLogout}>
                Sign out
              </button>
            </div>
          </div>
        </div>
      </header>

      <main className="page">
        {/* Kept mounted while hidden: conversations aren't saved anywhere, so switching
            tabs mustn't throw one away. */}
        <div hidden={activeView !== 'ask'}>
          <Ask seasons={seasons} />
        </div>
        {activeView === 'upload' ? (
          <Upload onGoToDashboard={(season) => goTo('dashboard', season)} />
        ) : activeView === 'ask' ? null : seasonsError ? (
          <div className="panel panel-error" role="alert">
            <p>Couldn't load the list of seasons. Check that the backend is running, then try again.</p>
            <button
              type="button"
              className="button button-secondary button-small"
              onClick={() => {
                setSeasonsError(false)
                setSeasonsAttempt((n) => n + 1)
              }}
            >
              Try again
            </button>
          </div>
        ) : seasons === null ? (
          <Dashboard season={null} />
        ) : seasons.length === 0 ? (
          <div className="panel empty-state">
            <h1>No seasons imported yet</h1>
            <p>
              {canImport
                ? 'Import a TeamSnap registration export to see enrollment numbers here.'
                : 'Enrollment numbers will appear here once a season has been imported.'}
            </p>
            {canImport && (
              <button type="button" className="button button-primary" onClick={() => goTo('upload')}>
                Import a season file
              </button>
            )}
          </div>
        ) : (
          <Dashboard season={selectedSeason} />
        )}
      </main>
    </div>
  )
}

export default App
