import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { ChangeText, DivisionTable, Highlights } from './Comparison'
import { formatPct } from './format'
import type { SeasonComparison } from './Comparison'
import Returning from './Returning'
import type { ReturningSummary } from './Returning'

interface EnrollmentSummary {
  season: string
  found: boolean
  total_enrolled: number | null
  by_division: Record<string, number>
  last_updated: string | null
}

function formatLastUpdated(iso: string | null): string {
  if (!iso) return 'Not yet imported'
  const date = new Date(iso)
  return date.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

interface Loaded<T> {
  data: T | null
  error: boolean
  loading: boolean
  retry: () => void
}

/** Fetch one JSON endpoint for the selected season. Answers for an older season are ignored. */
function useSeasonData<T>(path: string, season: string | null): Loaded<T> {
  const url = season ? `/api/${path}?season=${encodeURIComponent(season)}` : null
  const [result, setResult] = useState<{ url: string; data: T | null; error: boolean } | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!url) return
    let live = true
    fetch(url)
      .then((res) => {
        if (!res.ok) throw new Error(String(res.status))
        return res.json()
      })
      .then((data: T) => {
        if (live) setResult({ url, data, error: false })
      })
      .catch(() => {
        if (live) setResult({ url, data: null, error: true })
      })
    return () => {
      live = false
    }
  }, [url, attempt])

  const current = result && result.url === url ? result : null
  return {
    data: current?.data ?? null,
    error: current?.error ?? false,
    loading: url === null || current === null,
    retry: () => {
      setResult(null)
      setAttempt((n) => n + 1)
    },
  }
}

function SectionError({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div className="section-error" role="alert">
      <p>Couldn't load {what}. Check that the backend is running, then try again.</p>
      <button type="button" className="button button-secondary button-small" onClick={onRetry}>
        Try again
      </button>
    </div>
  )
}

function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="skeleton-block" aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className="skeleton-line" />
      ))}
    </div>
  )
}

function Stat({ label, value, note, tone }: { label: string; value: ReactNode; note: ReactNode; tone?: 'muted' }) {
  return (
    <div className="stat">
      <p className="stat-label">{label}</p>
      <p className={`stat-value${tone === 'muted' ? ' stat-value-muted' : ''}`}>{value}</p>
      <p className="stat-note">{note}</p>
    </div>
  )
}

function lastYearOf(season: string): string {
  const [type, year] = season.split(' ')
  return year ? `${type} ${Number(year) - 1}` : 'a season a year earlier'
}

/** The four headline numbers for the selected season. */
function StatStrip({
  summary,
  comparison,
  returning,
}: {
  summary: EnrollmentSummary
  comparison: SeasonComparison | null
  returning: ReturningSummary | null
}) {
  const enrolled = summary.total_enrolled ?? 0
  const totals = comparison?.totals ?? null
  const comparable = comparison?.comparable_season ?? null

  let change: ReactNode
  if (comparison === null) {
    change = (
      <Stat
        label="Compared with last year"
        value="N/A"
        tone="muted"
        note={`Couldn't load the ${summary.season} comparison. See Divisions below.`}
      />
    )
  } else if (comparable === null || totals === null) {
    change = (
      <Stat
        label="Compared with last year"
        value="N/A"
        tone="muted"
        note={`No ${lastYearOf(summary.season)} on record to compare with.`}
      />
    )
  } else {
    change = (
      <Stat
        label={`vs ${comparable}`}
        value={<ChangeText change={totals.change} pct={null} />}
        note={
          <>
            {totals.change_pct !== null && `${formatPct(totals.change_pct)} · `}
            {totals.prior} enrolled in {comparable}
          </>
        }
      />
    )
  }

  let back: ReactNode
  if (returning === null) {
    back = (
      <Stat
        label="Returning players"
        value="N/A"
        tone="muted"
        note={`Couldn't load the ${summary.season} returning-player numbers. See below.`}
      />
    )
  } else if (returning.returning === null) {
    back = (
      <Stat
        label="Returning players"
        value="N/A"
        tone="muted"
        note="First season on record, so there's no earlier season to compare against."
      />
    )
  } else {
    const pending = returning.returning_awaiting_review ?? 0
    back = (
      <Stat
        label="Returning players"
        value={enrolled > 0 ? `${Math.round((returning.returning / enrolled) * 100)}%` : 'N/A'}
        note={
          <>
            {returning.returning} of {enrolled} played an earlier season
            {pending > 0 && ` (${pending} awaiting review)`}
          </>
        }
      />
    )
  }

  let retention: ReactNode
  if (returning === null) {
    retention = (
      <Stat
        label="Retention"
        value="N/A"
        tone="muted"
        note={`Couldn't load the ${summary.season} retention numbers. See below.`}
      />
    )
  } else if (returning.reregistered === null) {
    retention = (
      <Stat
        label="Retention"
        value="N/A"
        tone="muted"
        note={`Not known yet, because ${summary.season} is the most recent season.`}
      />
    )
  } else if (returning.retention_rate === null) {
    retention = (
      <Stat label="Retention" value="N/A" tone="muted" note="No players could have come back." />
    )
  } else {
    const couldReturn = enrolled - (returning.aged_out ?? 0)
    retention = (
      <Stat
        label="Retention"
        value={`${Math.round(returning.retention_rate)}%`}
        note={
          <>
            {returning.reregistered} of the {couldReturn} players who could have come back did.
            Aged-out players don’t count against it.
          </>
        }
      />
    )
  }

  return (
    <section className="stats" aria-label={`${summary.season} headline numbers`}>
      <Stat label="Enrolled" value={enrolled} note={`Complete registrations in ${summary.season}`} />
      {change}
      {back}
      {retention}
    </section>
  )
}

function Dashboard({ season }: { season: string | null }) {
  const enrollment = useSeasonData<EnrollmentSummary>('enrollment-summary', season)
  const comparisonData = useSeasonData<SeasonComparison>('season-comparison', season)
  const returningData = useSeasonData<ReturningSummary>('returning-summary', season)

  const summary = enrollment.data
  const comparison =
    comparisonData.data?.found && comparisonData.data.season === summary?.season ? comparisonData.data : null
  const returning =
    returningData.data?.found && returningData.data.season === summary?.season ? returningData.data : null

  return (
    <div className="dashboard" aria-busy={enrollment.loading}>
      <div className="page-head">
        <h1>{season ? `${season} enrollment` : 'Enrollment'}</h1>
        {summary?.found && (
          <p className="page-meta">Last updated {formatLastUpdated(summary.last_updated)}</p>
        )}
      </div>

      {enrollment.error ? (
        <div className="panel">
          <SectionError what={`the ${season} enrollment numbers`} onRetry={enrollment.retry} />
        </div>
      ) : enrollment.loading || comparisonData.loading || returningData.loading ? (
        <section className="stats stats-loading" aria-label="Loading headline numbers">
          {[0, 1, 2, 3].map((i) => (
            <div className="stat" key={i}>
              <Skeleton lines={3} />
            </div>
          ))}
        </section>
      ) : summary && !summary.found ? (
        <div className="panel empty-state">
          <p>No enrollment data for {season}.</p>
        </div>
      ) : (
        summary && <StatStrip summary={summary} comparison={comparison} returning={returning} />
      )}

      {!enrollment.error && !(summary && !summary.found) && (
        <div className="dashboard-grid">
          <section className="panel" aria-labelledby="divisions-heading">
            <div className="panel-head">
              <h2 id="divisions-heading">Divisions</h2>
              {comparison?.comparable_season && (
                <p className="panel-sub">Compared with {comparison.comparable_season}</p>
              )}
            </div>
            {comparisonData.error ? (
              <SectionError what={`the ${season} division numbers`} onRetry={comparisonData.retry} />
            ) : comparisonData.loading || enrollment.loading ? (
              <Skeleton lines={6} />
            ) : comparison ? (
              <>
                <Highlights comparison={comparison} />
                <DivisionTable comparison={comparison} />
              </>
            ) : (
              <p className="muted-text">No division numbers for {season}.</p>
            )}
          </section>

          <section className="panel" aria-labelledby="returning-heading">
            <div className="panel-head">
              <h2 id="returning-heading">Returning players</h2>
            </div>
            {returningData.error ? (
              <SectionError what={`the ${season} returning-player numbers`} onRetry={returningData.retry} />
            ) : returningData.loading || enrollment.loading ? (
              <Skeleton lines={8} />
            ) : returning ? (
              <Returning summary={returning} comparison={comparison} />
            ) : (
              <p className="muted-text">No returning-player numbers for {season}.</p>
            )}
          </section>
        </div>
      )}
    </div>
  )
}

export default Dashboard
