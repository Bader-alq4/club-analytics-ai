import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { AlertIcon, CheckIcon } from './Icons'

interface ImportReport {
  success: boolean
  season: string
  season_created: boolean
  rows_received: number
  added: number
  updated: number
  skipped: number
  rejected: number
  birthdates_added: number
  warnings: string[]
  errors: string[]
  fatal_reason: string | null
  matching: { new_auto: number; new_pending: number; updated: number; already_recorded: number } | null
}

interface SeasonPreview {
  season: string
  exists: boolean
  registrations: number
}

const MIN_YEAR = 2000
const MAX_YEAR = 2100

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

/** Shown instead of the form once an import has succeeded, so it's unmistakably done. */
function ImportDone({
  report,
  onGoToDashboard,
  onImportAnother,
}: {
  report: ImportReport
  onGoToDashboard: (season: string) => void
  onImportAnother: () => void
}) {
  const issues = [...report.warnings, ...report.errors]
  return (
    <div className="panel import-done" role="status">
      <h1>
        <span className="done-icon">
          <CheckIcon />
        </span>
        Import complete
      </h1>
      <p className="done-season">
        {report.season_created ? 'Created a new season: ' : 'Updated the existing season: '}
        <strong>{report.season}</strong>
      </p>

      <ul className="done-facts">
        <li>
          {plural(report.rows_received, 'row')} read: {report.added} added, {report.updated}{' '}
          updated, {report.skipped} already up to date
          {report.rejected > 0 && `, ${report.rejected} rejected`}
        </li>
        {report.birthdates_added > 0 && (
          <li>Birthdates filled in for {plural(report.birthdates_added, 'player')} already on file</li>
        )}
        {report.matching && (
          <li>
            Matched against other seasons: {report.matching.new_auto} new automatic,{' '}
            {report.matching.new_pending} new to review, {report.matching.updated} updated from newer
            data
          </li>
        )}
        <li>The dashboard already shows these numbers.</li>
      </ul>

      {report.matching && report.matching.new_pending > 0 && (
        <p className="done-next">
          Next: some possible matches need your review. Run{' '}
          <code>scripts/review_matches.py review</code>.
        </p>
      )}

      {issues.length > 0 && (
        <div className="notice notice-warning done-issues">
          <AlertIcon className="notice-icon" />
          <div>
          <p>
            Worth a look: {plural(issues.length, 'note')} from this file.
          </p>
          <ul>
            {issues.map((issue, i) => (
              <li key={i}>{issue}</li>
            ))}
          </ul>
          </div>
        </div>
      )}

      <div className="done-actions">
        <button type="button" className="button button-primary" onClick={() => onGoToDashboard(report.season)}>
          Go to dashboard
        </button>
        <button type="button" className="button button-secondary" onClick={onImportAnother}>
          Import another file
        </button>
      </div>
    </div>
  )
}

function Upload({ onGoToDashboard }: { onGoToDashboard: (season: string) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [year, setYear] = useState('')
  const [seasonType, setSeasonType] = useState<'Spring' | 'Fall'>('Spring')
  const [submitting, setSubmitting] = useState(false)
  const [report, setReport] = useState<ImportReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<SeasonPreview | null>(null)

  const yearNumber = Number(year)
  const yearValid = /^\d{4}$/.test(year) && yearNumber >= MIN_YEAR && yearNumber <= MAX_YEAR
  const seasonLabel = `${seasonType} ${year}`

  useEffect(() => {
    if (!yearValid) return
    const params = new URLSearchParams({ season_type: seasonType, year })
    fetch(`/api/season-preview?${params}`)
      .then((res) => (res.ok ? res.json() : null))
      .then(setPreview)
      .catch(() => setPreview(null))
  }, [seasonType, year, yearValid])

  // Only show a preview that matches what's currently selected.
  const currentPreview = yearValid && preview?.season === seasonLabel ? preview : null

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    if (!file) {
      setError('Choose a file first.')
      return
    }

    setSubmitting(true)
    setError(null)
    setReport(null)

    const formData = new FormData()
    formData.append('file', file)
    formData.append('year', year)
    formData.append('season_type', seasonType)

    try {
      const res = await fetch('/api/import', { method: 'POST', body: formData })
      if (!res.ok) {
        const body = await res.json()
        setError(body.detail ?? 'Import failed.')
        return
      }
      setReport(await res.json())
    } catch {
      setError('Could not reach the backend.')
    } finally {
      setSubmitting(false)
    }
  }

  function importAnother() {
    setReport(null)
    setFile(null)
    setYear('')
    setError(null)
  }

  if (report && !report.fatal_reason) {
    return (
      <ImportDone report={report} onGoToDashboard={onGoToDashboard} onImportAnother={importAnother} />
    )
  }

  return (
    <>
      <div className="page-head page-head-stacked">
        <h1>Import a season file</h1>
        <p className="page-meta">Upload a TeamSnap registration export (CSV).</p>
      </div>

      <form onSubmit={handleSubmit} className="panel upload-form">
        <label>
          CSV file
          <input
            type="file"
            accept=".csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>

        <label>
          Season
          <select
            value={seasonType}
            onChange={(e) => setSeasonType(e.target.value as 'Spring' | 'Fall')}
          >
            <option value="Spring">Spring</option>
            <option value="Fall">Fall</option>
          </select>
        </label>

        <label>
          Year
          <input
            type="number"
            min={MIN_YEAR}
            max={MAX_YEAR}
            placeholder="2026"
            value={year}
            onChange={(e) => setYear(e.target.value)}
            required
          />
        </label>

        {currentPreview && (
          <p
            className={currentPreview.exists ? 'season-preview' : 'season-preview season-preview-new'}
            role="status"
          >
            {currentPreview.exists ? (
              <>
                This will <strong>update the existing {currentPreview.season}</strong> season (
                {currentPreview.registrations} registrations already saved). Registrations already
                there are updated, never duplicated.
              </>
            ) : (
              <>
                This will <strong>create a new season: {currentPreview.season}</strong>. Only right
                if you haven't imported {currentPreview.season} before. Otherwise, check the year.
              </>
            )}
          </p>
        )}

        <button type="submit" className="button button-primary" disabled={submitting}>
          {submitting ? 'Importing…' : 'Import'}
        </button>
      </form>

      {error && (
        <p className="notice notice-danger" role="alert">
          <AlertIcon className="notice-icon" />
          <span>{error}</span>
        </p>
      )}

      {report?.fatal_reason && (
        <p className="notice notice-danger" role="alert">
          <AlertIcon className="notice-icon" />
          <span>Import failed and no data was changed: {report.fatal_reason}</span>
        </p>
      )}
    </>
  )
}

export default Upload
