import type { ReactNode } from 'react'
import PlayerNames from './PlayerNames'
import { AlertIcon } from './Icons'
import type { SeasonComparison } from './Comparison'

export interface ReturningSummary {
  season: string
  found: boolean
  enrolled: number | null
  returning: number | null
  new: number | null
  returning_awaiting_review: number | null
  reregistered: number | null
  next_season: string | null
  reregistered_next_season: number | null
  reregistered_after_gap: number | null
  came_back_after_gap_in: { season: string; count: number }[] | null
  aged_out: number | null
  did_not_reregister: number | null
  retention_awaiting_review: number | null
  retention_rate: number | null
  in_last_u18_year: number | null
  ages_out_after: string | null
  matching_current: boolean
}

// One color per meaning, the same in every bar: came back, new, aged out, did not
// re-register (a neutral gray, never a judgment), awaiting review.
type Tone = 'back' | 'new' | 'aged' | 'gone' | 'pending'

interface Part {
  label: string
  value: number
  tone: Tone
}

function share(value: number, total: number): string {
  return total > 0 ? `${Math.round((value / total) * 100)}%` : 'N/A'
}

function describe(part: Part, total: number): string {
  return `${part.label}: ${part.value} of ${total} (${share(part.value, total)})`
}

function Breakdown({
  title,
  total,
  parts,
  unknown,
  detail,
  children,
}: {
  title: string
  total: number
  parts: Part[] | null
  unknown: string
  detail?: string | null
  children?: ReactNode
}) {
  if (parts === null) {
    return (
      <div className="breakdown">
        <h3>{title}</h3>
        <p className="breakdown-unknown">{unknown}</p>
        {detail && <p className="breakdown-detail">{detail}</p>}
        {children}
      </div>
    )
  }

  const visible = parts.filter((p) => p.value > 0)
  const pending = parts.find((p) => p.tone === 'pending')?.value ?? 0

  return (
    <div className="breakdown">
      <h3>{title}</h3>
      <div
        className="segbar"
        role="img"
        aria-label={`${title}. ${visible.map((p) => describe(p, total)).join('. ')}.`}
      >
        {visible.map((p) => (
          <span
            key={p.label}
            className={`segment tone-${p.tone}`}
            style={{ flexGrow: p.value }}
            tabIndex={0}
            data-tip={describe(p, total)}
            aria-label={describe(p, total)}
          />
        ))}
      </div>
      <ul className="breakdown-rows">
        {parts
          .filter((p) => p.tone !== 'pending' || p.value > 0)
          .map((p) => (
            <li key={p.label}>
              <span className={`swatch tone-${p.tone}`} aria-hidden="true" />
              <span className="row-label">{p.label}</span>
              <span className="row-count">{p.value}</span>
              <span className="row-share">{p.tone === 'pending' ? '' : share(p.value, total)}</span>
            </li>
          ))}
      </ul>
      {detail && <p className="breakdown-detail">{detail}</p>}
      {pending > 0 && (
        <p className="breakdown-note">
          {pending === 1 ? '1 player has' : `${pending} players have`} a possible match waiting
          for review, so these counts aren't final yet.
        </p>
      )}
      {children}
    </div>
  )
}

function Returning({
  summary,
  comparison,
}: {
  summary: ReturningSummary
  comparison: SeasonComparison | null
}) {
  const total = summary.enrolled ?? 0

  const composition = comparison?.composition
  const backDetail =
    composition && comparison?.comparable_season && (summary.returning ?? 0) > 0
      ? `Of the ${summary.returning} returning, ${composition.back_from_comparable} played ` +
        `${comparison.comparable_season} and ${composition.returning_from_other_seasons} came ` +
        `back from other seasons.`
      : null

  const lookingBack: Part[] | null =
    summary.returning === null
      ? null
      : [
          { label: 'Returning', value: summary.returning, tone: 'back' },
          { label: 'New', value: summary.new ?? 0, tone: 'new' },
          { label: 'Awaiting review', value: summary.returning_awaiting_review ?? 0, tone: 'pending' },
        ]

  const lookingForward: Part[] | null =
    summary.reregistered === null
      ? null
      : [
          { label: 'Re-registered', value: summary.reregistered, tone: 'back' },
          { label: 'Aged out', value: summary.aged_out ?? 0, tone: 'aged' },
          { label: 'Did not re-register', value: summary.did_not_reregister ?? 0, tone: 'gone' },
          { label: 'Awaiting review', value: summary.retention_awaiting_review ?? 0, tone: 'pending' },
        ]

  const cameBack = summary.reregistered ?? 0
  const afterGap = summary.reregistered_after_gap ?? 0
  const gapSeasons = summary.came_back_after_gap_in ?? []
  const gapText =
    gapSeasons.length === 1
      ? ` and ${afterGap} skipped ${summary.next_season} and came back in ${gapSeasons[0].season}.`
      : gapSeasons.length > 1
        ? ` and ${afterGap} skipped ${summary.next_season} and came back in a later season: ` +
          `${gapSeasons.map((g) => `${g.count} in ${g.season}`).join(', ')}.`
        : ` and ${afterGap} skipped ${summary.next_season} and came back in a later season.`
  const comebackDetail =
    cameBack > 0 && summary.next_season
      ? `Of the ${cameBack} who re-registered, ${summary.reregistered_next_season} came back the very next season (${summary.next_season})` +
        (afterGap > 0 ? gapText : '. None skipped a season first.')
      : null

  const lastYear = summary.in_last_u18_year ?? 0
  const when =
    summary.ages_out_after === summary.season ? 'after this season' : `after ${summary.ages_out_after}`
  const agingOutDetail =
    lookingForward === null
      ? lastYear > 0
        ? `Planning ahead: ${lastYear} current U18 ${lastYear === 1 ? 'player is' : 'players are'} in ` +
          `their last U18 year and will age out ${when}.`
        : 'Planning ahead: no current U18 players are in their last U18 year.'
      : comebackDetail

  return (
    <div className="returning">

      {!summary.matching_current && (
        <p className="notice notice-warning" role="status">
          <AlertIcon className="notice-icon" />
          <span>
            Some seasons haven't been matched against each other yet, so these counts may be
            incomplete.
          </span>
        </p>
      )}

      <Breakdown
        title="Compared with earlier seasons"
        total={total}
        parts={lookingBack}
        unknown="First season on record, so there's no earlier season to compare against."
        detail={backDetail}
      />
      <Breakdown
        title="Did they come back?"
        total={total}
        parts={lookingForward}
        unknown="This is the most recent season, so the next season hasn't happened yet."
        detail={agingOutDetail}
      >
        {lookingForward === null ? (
          <PlayerNames
            key={`${summary.season}-last`}
            season={summary.season}
            list="in_last_u18_year"
            count={summary.in_last_u18_year ?? 0}
            who={`in their last U18 year (age out after ${summary.ages_out_after})`}
          />
        ) : (
          <>
            <PlayerNames
              key={`${summary.season}-aged`}
              season={summary.season}
              list="aged_out"
              count={summary.aged_out ?? 0}
              who={`who aged out after ${summary.season}`}
            />
            <PlayerNames
              key={`${summary.season}-dnr`}
              season={summary.season}
              list="did_not_reregister"
              count={summary.did_not_reregister ?? 0}
              who={`from ${summary.season} who didn't re-register`}
              note="for any later season. Players who aged out aren't included."
            />
          </>
        )}
      </Breakdown>

      <div className="returning-definitions">
        <p>
          Returning and re-registered count any season, Spring or Fall. Aged out means played U18
          and too old for U18 next season, judged by birth year, where a season year runs Fall through
          the following Spring (e.g. 2026-27 U18 is born 2009 or later).
        </p>
      </div>
    </div>
  )
}

export default Returning
