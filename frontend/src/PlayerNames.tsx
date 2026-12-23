import { useState } from 'react'

interface NamedPlayer {
  name: string
  division: string
}

type ListName = 'aged_out' | 'did_not_reregister' | 'in_last_u18_year'

type PlayerLists = Record<ListName, NamedPlayer[] | null>

/** A "Show names" toggle. Names are fetched only when it's opened, never with the page. */
function PlayerNames({
  season,
  list,
  count,
  who,
  note,
}: {
  season: string
  list: ListName
  count: number
  who: string
  note?: string
}) {
  const [open, setOpen] = useState(false)
  const [players, setPlayers] = useState<NamedPlayer[] | null>(null)
  const [error, setError] = useState(false)

  if (count === 0) return null
  const description = `${count === 1 ? 'the 1 player' : `the ${count} players`} ${who}`

  async function toggle() {
    if (open) {
      setOpen(false)
      return
    }
    setOpen(true)
    if (players !== null) return
    try {
      const res = await fetch(`/api/player-lists?season=${encodeURIComponent(season)}`)
      const data: PlayerLists = await res.json()
      setPlayers(data[list] ?? [])
    } catch {
      setError(true)
    }
  }

  return (
    <div className="age-out-names">
      <button type="button" className="link-button" aria-expanded={open} onClick={toggle}>
        {open ? 'Hide names' : `Show names of ${description}`}
      </button>
      {open && error && <p className="breakdown-note">Couldn't load the names.</p>}
      {open && players && (
        <>
        <p className="names-heading" id={`${list}-${season}-heading`}>
          {description.charAt(0).toUpperCase() + description.slice(1)}
          {note && ` ${note}`}
        </p>
        <table className="names-table" aria-labelledby={`${list}-${season}-heading`}>
          <tbody>
            {players.map((p) => (
              <tr key={`${p.division}-${p.name}`}>
                <td>{p.name}</td>
                <td>{p.division}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </>
      )}
    </div>
  )
}

export default PlayerNames
