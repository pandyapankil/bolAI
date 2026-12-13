import type { SessionState } from './api'
import './RideFares.css'

// Buttons replay the caller's spoken choices as intentional digital input, never an approval or a client-supplied fare.
export function RideFares({ session, onSay }: {
  session: SessionState
  onSay: (words: string, source?: 'keypad' | 'text') => void
}) {
  const quotes = session.ride_options || []
  const isRideSelection = session.state === 'ride_flow' && (session.sub_step === 'select_vehicle' || session.sub_step === 'confirm_booking')
  if (!quotes.length && !isRideSelection) return null

  const providers = quotes.some(q => q.provider)
  const lowest = quotes.length ? Math.min(...quotes.map(q => q.fare)) : 0
  const earliest = quotes.length ? Math.min(...quotes.map(q => q.eta_minutes)) : 0
  const pending = session.sub_step === 'confirm_booking'

  return (
    <section className="ride-fares bolai-tabular" aria-label="Simulated ride fares">
      <div className="fare-caption">
        <strong>{providers ? 'Provider fares' : 'Ride fares'} · Simulated</strong>
        <span>
          {!quotes.length
            ? (session.max_budget != null ? `No rides within ₹${session.max_budget} budget` : 'No eligible rides')
            : (pending ? 'Awaiting approval · Not booked' : 'Say a number to select')}
        </span>
        {!providers && quotes.length > 0 && (
          <button type="button" className="fare-compare" onClick={() => onSay('Compare fares', 'text')}>
            Compare fares
          </button>
        )}
      </div>
      {quotes.length === 0 ? (
        <div className="fare-empty" style={{ fontSize: 12, color: '#6E675F', padding: '6px 2px' }}>
          {session.max_budget != null
            ? `No rides available within your ₹${session.max_budget} budget.`
            : 'No rides match your current filters.'}
        </div>
      ) : (
        <div className="fare-options">
          {quotes.map((q, i) => {
            const selected = pending && q.provider === session.ride_provider && q.type === session.ride_type
            const bestPrice = quotes.length > 1 && q.fare === lowest
            const fastest = quotes.length > 1 && q.eta_minutes === earliest
            return (
              <button key={`${q.provider}-${q.type}`} type="button" aria-pressed={selected}
                onClick={() => onSay(String(i + 1), 'keypad')}>
                <span>{i + 1}. {q.provider} {q.type === 'auto' ? 'Auto' : 'Car'}</span>
                <span className="fare-amount"><strong>₹{q.fare}</strong> {q.eta_minutes} min</span>
                {selected ? <b>✓ Selected</b> : bestPrice ? <b>Lowest fare</b> : fastest ? <b>Fastest pickup</b> : null}
              </button>
            )
          })}
        </div>
      )}
    </section>
  )
}
