import { ArrowDown, ArrowUp } from './Icons'
import { formatPct } from './format'

export interface Change {
  label: string
  prior: number | null
  current: number | null
  change: number | null
  change_pct: number | null
}

export interface SeasonComparison {
  season: string
  found: boolean
  comparable_season: string | null
  totals: Change | null
  divisions: Change[]
  genders: Change[]
  composition: {
    back_from_comparable: number
    returning_from_other_seasons: number
    new: number
    awaiting_review: number
  } | null
  movers: {
    biggest_gain: Change[]
    biggest_drop: Change[]
    started: string[]
    stopped: string[]
  } | null
}

function joinNames(names: string[]): string {
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

function moverLine(rows: Change[]): string {
  return joinNames(rows.map((d) => `${d.label} (${d.prior} → ${d.current})`))
}

/** One line per notable change vs last year: the "what moved" summary above the table. */
export function Highlights({ comparison }: { comparison: SeasonComparison }) {
  const m = comparison.movers
  if (!m) return null
  const items: { key: string; label: string; text: string; change?: Change }[] = []
  if (m.biggest_gain.length)
    items.push({ key: 'gain', label: 'Biggest gain', text: moverLine(m.biggest_gain), change: m.biggest_gain[0] })
  if (m.biggest_drop.length)
    items.push({ key: 'drop', label: 'Biggest drop', text: moverLine(m.biggest_drop), change: m.biggest_drop[0] })
  if (m.started.length)
    items.push({ key: 'started', label: 'New this season', text: joinNames(m.started) })
  if (m.stopped.length)
    items.push({ key: 'stopped', label: 'Not running this season', text: joinNames(m.stopped) })
  if (!items.length) return null

  return (
    <ul className="highlights" aria-label={`What changed since ${comparison.comparable_season}`}>
      {items.map((item) => (
        <li key={item.key}>
          <span className="highlight-label">{item.label}</span>
          <span className="highlight-text">
            {item.text}
            {item.change && (
              <>
                {' '}
                <ChangeText change={item.change.change} pct={item.change.change_pct} />
              </>
            )}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** A signed change with an arrow, so direction never depends on color alone. */
export function ChangeText({ change, pct }: { change: number | null; pct: number | null }) {
  if (change === null) return <span className="change change-none">N/A</span>
  if (change === 0) return <span className="change change-flat">no change</span>
  const up = change > 0
  return (
    <span className={`change ${up ? 'change-up' : 'change-down'}`}>
      {up ? <ArrowUp /> : <ArrowDown />}
      {up ? '+' : '−'}
      {Math.abs(change)}
      {pct !== null && <span className="change-pct"> ({formatPct(pct)})</span>}
    </span>
  )
}

function Count({ value }: { value: number | null }) {
  return value === null ? <span className="didnt-run">didn't run</span> : <>{value}</>
}

function Row({ row, compare, total }: { row: Change; compare: boolean; total?: boolean }) {
  return (
    <tr className={total ? 'total-row' : undefined}>
      <td>{row.label}</td>
      {compare && (
        <td>
          <Count value={row.prior} />
        </td>
      )}
      <td>
        <Count value={row.current} />
      </td>
      {compare && (
        <td>
          <ChangeText change={row.change} pct={row.change_pct} />
        </td>
      )}
    </tr>
  )
}

export function DivisionTable({ comparison }: { comparison: SeasonComparison }) {
  const compare = comparison.comparable_season !== null
  const shown = compare ? comparison.divisions : comparison.divisions.filter((d) => d.current !== null)

  return (
    <table className="division-table">
      <thead>
        <tr>
          <th>Division</th>
          {compare && <th>{comparison.comparable_season}</th>}
          <th>{compare ? comparison.season : 'Enrolled'}</th>
          {compare && <th>Change</th>}
        </tr>
      </thead>
      <tbody>
        {shown.map((d) => (
          <Row key={d.label} row={d} compare={compare} />
        ))}
      </tbody>
      <tfoot>
        {comparison.genders.map((g) => (
          <Row key={g.label} row={{ ...g, label: `All ${g.label}` }} compare={compare} total />
        ))}
      </tfoot>
    </table>
  )
}
