import { useEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { AlertIcon } from './Icons'

// Mirrors the backend's ShownAnswer / AskResponse (app/assistant/answer.py, api.py).
interface ShownFact {
  statement: string
  value: number | null
  tool: string
  season: string | null
  as_of: string | null
}

interface ShownAnswer {
  facts: ShownFact[]
  possible_explanations: string[]
  limitations: string[]
  recommended_actions: string[]
  could_not_answer: string | null
}

type Outcome =
  | 'answered'
  | 'could_not_answer'
  | 'failed_verification'
  | 'too_many_steps'
  | 'refused'
  | 'model_error'
  | 'blocked_name'

interface AskResponse {
  outcome: Outcome
  verified: boolean
  answer: ShownAnswer
  questions_left_today: number
}

interface Turn {
  id: number
  question: string
  status: 'waiting' | 'done' | 'error'
  response?: AskResponse
  error?: string
}

const MAX_QUESTION_LENGTH = 1000
const HISTORY_SENT = 6

const SOURCE_LABELS: Record<string, string> = {
  get_enrollment_summary: 'Enrollment',
  compare_seasons: 'Comparison with the year before',
  get_returning_summary: 'Returning players',
  list_seasons: 'Seasons on record',
}

/** Stored times are UTC without a zone marker; read them as UTC, show the local date. */
function formatAsOf(iso: string | null): string | null {
  if (!iso) return null
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString(undefined, { dateStyle: 'medium' })
}

function sourceText(fact: ShownFact): string {
  const parts = [SOURCE_LABELS[fact.tool] ?? fact.tool]
  if (fact.season) parts.push(fact.season)
  const asOf = formatAsOf(fact.as_of)
  if (asOf) parts.push(`data as of ${asOf}`)
  return parts.join(', ')
}

/** Questions that name real seasons, so nobody has to guess what to ask. */
function suggestions(seasonsNewestFirst: string[]): string[] {
  const [latest, previous] = seasonsNewestFirst
  if (!latest) return []
  const out: string[] = []
  const [type, year] = latest.split(' ')
  const yearBefore = `${type} ${Number(year) - 1}`
  if (seasonsNewestFirst.includes(yearBefore)) {
    out.push(`How did ${latest} compare with ${yearBefore}?`)
  }
  out.push(`Which divisions ran in ${latest}, and how many players were in each?`)
  if (previous) {
    out.push(`How many ${previous} players re-registered, and what was the retention rate?`)
    out.push(`How many players in ${latest} were new, and how many came back?`)
  }
  return out
}

function errorMessage(status: number, detail: unknown): string {
  if (status === 401) return 'Your sign-in has ended. Reload the page and sign in again.'
  if ((status === 429 || status === 503) && typeof detail === 'string') return detail
  if (status === 422) return `Questions can be up to ${MAX_QUESTION_LENGTH} characters.`
  return "Couldn't reach the assistant. Check that the backend is running, then try again."
}

function List({ items }: { items: string[] }) {
  return (
    <ul className="answer-list">
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </ul>
  )
}

function AnswerView({ response }: { response: AskResponse }) {
  const { answer, outcome } = response
  const hasContent =
    answer.facts.length > 0 ||
    answer.possible_explanations.length > 0 ||
    answer.limitations.length > 0 ||
    answer.recommended_actions.length > 0

  // Anything other than a normal answer or an honest "can't answer from this data" is a
  // warning: the answer was held back, blocked, or something failed.
  const warning = outcome !== 'answered' && outcome !== 'could_not_answer'

  return (
    <div className="answer">
      {answer.could_not_answer && (
        <p className={`notice ${warning ? 'notice-warning' : 'notice-plain'}`}>
          <AlertIcon className="notice-icon" />
          <span>{answer.could_not_answer}</span>
        </p>
      )}

      {answer.facts.length > 0 && (
        <section className="answer-section">
          <h3>Facts</h3>
          <ul className="facts">
            {answer.facts.map((fact, i) => (
              <li key={i}>
                <p className="fact-statement">{fact.statement}</p>
                <p className="fact-source">From: {sourceText(fact)}</p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {answer.possible_explanations.length > 0 && (
        <section className="answer-section">
          <h3>Possible explanations</h3>
          <p className="answer-caveat">Possibilities to look into, not findings.</p>
          <List items={answer.possible_explanations} />
        </section>
      )}

      {answer.limitations.length > 0 && (
        <section className="answer-section">
          <h3>Limitations</h3>
          <List items={answer.limitations} />
        </section>
      )}

      {answer.recommended_actions.length > 0 && (
        <section className="answer-section">
          <h3>Recommended actions</h3>
          <List items={answer.recommended_actions} />
        </section>
      )}

      {!hasContent && !answer.could_not_answer && (
        <p className="muted-text">The assistant didn't return anything for this question.</p>
      )}
    </div>
  )
}

export default function Ask({ seasons }: { seasons: string[] | null }) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [questionsLeft, setQuestionsLeft] = useState<number | null>(null)
  const nextId = useRef(1)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const lastTurnRef = useRef<HTMLLIElement>(null)

  const waiting = turns.some((t) => t.status === 'waiting')
  const trimmed = draft.trim()
  const outOfQuestions = questionsLeft === 0

  useEffect(() => {
    lastTurnRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [turns])

  async function send(question: string, earlier: Turn[]) {
    const id = nextId.current++
    setTurns([...earlier, { id, question, status: 'waiting' }])

    // Follow-ups: send the last few answered turns. A blocked turn is never resent,
    // since its question contains a name and would block every later question too.
    const history = earlier
      .filter((t) => t.status === 'done' && t.response && t.response.outcome !== 'blocked_name')
      .slice(-HISTORY_SENT)
      .map((t) => ({ question: t.question, answer: t.response!.answer }))

    let update: Partial<Turn>
    try {
      const res = await fetch('/api/assistant/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, history }),
      })
      const body = await res.json().catch(() => null)
      if (res.ok && body) {
        update = { status: 'done', response: body as AskResponse }
        setQuestionsLeft((body as AskResponse).questions_left_today)
      } else {
        if (res.status === 429) setQuestionsLeft(0)
        update = { status: 'error', error: errorMessage(res.status, body?.detail) }
      }
    } catch {
      update = { status: 'error', error: errorMessage(0, null) }
    }
    setTurns((current) => current.map((t) => (t.id === id ? { ...t, ...update } : t)))
    inputRef.current?.focus()
  }

  function submit(event?: FormEvent) {
    event?.preventDefault()
    if (!trimmed || waiting || outOfQuestions) return
    setDraft('')
    send(trimmed, turns)
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event)
  }

  function retry(turn: Turn) {
    send(
      turn.question,
      turns.filter((t) => t.id !== turn.id),
    )
  }

  function startOver() {
    setTurns([])
    setDraft('')
    inputRef.current?.focus()
  }

  const ideas = suggestions(seasons ?? [])

  return (
    <div className="ask">
      <div className="page-head page-head-stacked">
        <h1>Ask about the numbers</h1>
        <p className="page-meta">
          Answers use the same calculations as the dashboard, and every number shows where it
          came from. If a number can't be checked, the answer isn't shown.
        </p>
      </div>

      {turns.length === 0 ? (
        <div className="panel ask-empty">
          <h2>Try one of these</h2>
          {ideas.length > 0 ? (
            <ul className="suggestions">
              {ideas.map((idea) => (
                <li key={idea}>
                  <button
                    type="button"
                    className="suggestion"
                    onClick={() => {
                      setDraft(idea)
                      inputRef.current?.focus()
                    }}
                  >
                    {idea}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted-text">
              Ask about enrollment, divisions, returning players, or comparisons with the year
              before.
            </p>
          )}
        </div>
      ) : (
        <ol className="conversation" aria-live="polite">
          {turns.map((turn, i) => (
            <li key={turn.id} className="turn" ref={i === turns.length - 1 ? lastTurnRef : undefined}>
              <p className="turn-question">
                <span className="visually-hidden">You asked: </span>
                {turn.question}
              </p>
              <div className="panel turn-answer" aria-busy={turn.status === 'waiting'}>
                {turn.status === 'waiting' && (
                  <div className="skeleton-block" aria-label="Looking up the numbers">
                    <span className="skeleton-line" />
                    <span className="skeleton-line" />
                    <span className="skeleton-line" />
                  </div>
                )}
                {turn.status === 'done' && turn.response && <AnswerView response={turn.response} />}
                {turn.status === 'error' && (
                  <div className="section-error" role="alert">
                    <p>{turn.error}</p>
                    {!outOfQuestions && (
                      <button
                        type="button"
                        className="button button-secondary button-small"
                        disabled={waiting}
                        onClick={() => retry(turn)}
                      >
                        Try again
                      </button>
                    )}
                  </div>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}

      <form className="panel composer" onSubmit={submit}>
        <label htmlFor="ask-question" className="visually-hidden">
          Your question
        </label>
        <textarea
          id="ask-question"
          ref={inputRef}
          rows={2}
          maxLength={MAX_QUESTION_LENGTH}
          placeholder={
            turns.length === 0 ? 'Ask a question about enrollment or returning players' : 'Ask a follow-up question'
          }
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          disabled={outOfQuestions}
        />
        <div className="composer-foot">
          <p className="composer-note">
            Don't type player names: the assistant only works with totals. Conversations aren't
            saved, so reloading the page starts a new one.
            {questionsLeft !== null && (
              <>
                {' '}
                <strong>
                  {questionsLeft} question{questionsLeft === 1 ? '' : 's'} left today.
                </strong>
              </>
            )}
          </p>
          <div className="composer-actions">
            {turns.length > 0 && (
              <button type="button" className="button button-quiet button-small" onClick={startOver} disabled={waiting}>
                New conversation
              </button>
            )}
            <button type="submit" className="button button-primary" disabled={!trimmed || waiting || outOfQuestions}>
              {waiting ? 'Asking…' : 'Ask'}
            </button>
          </div>
        </div>
      </form>
    </div>
  )
}
