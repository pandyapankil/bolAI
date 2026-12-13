import type { SessionState } from './api'
import './RideFares.css'

// Buttons replay the caller's spoken choices, never an approval or a client-supplied fare.
export function RideFares({ session, onSay }: {
  session: SessionState
  onSay: (words: string) => void
}) {
  const quotes = session.ride_options
  if (!quotes?.length) return null

  const providers = quotes.some(q => q.provider)
  const lowest = Math.min(...quotes.map(q => q.fare))
  const earliest = Math.min(...quotes.map(q => q.eta_minutes))
  const pending = session.sub_step === 'confirm_booking'

  return (
    <section className="ride-fares bolai-tabular" aria-label="Simulated ride fares">
      <div className="fare-caption">
        <strong>{providers ? 'Provider fares' : 'Ride fares'} · Simulated</strong>
        <span>{pending ? 'Awaiting approval · Not booked' : 'Say a number to select'}</span>
        {!providers && (
          <button type="button" className="fare-compare" onClick={() => onSay('Compare fares')}>
            Compare fares
          </button>
        )}
      </div>
      <div className="fare-options">
        {quotes.map((q, i) => {
          const selected = pending && q.provider === session.ride_provider && q.type === session.ride_type
          const bestPrice = quotes.length > 1 && q.fare === lowest
          const fastest = quotes.length > 1 && q.eta_minutes === earliest
          return (
            <button key={`${q.provider}-${q.type}`} type="button" aria-pressed={selected}
              onClick={() => onSay(String(i + 1))}>
              <span>{i + 1}. {q.provider} {q.type === 'auto' ? 'Auto' : 'Car'}</span>
              <span className="fare-amount"><strong>₹{q.fare}</strong> {q.eta_minutes} min</span>
              {selected ? <b>✓ Selected</b> : bestPrice ? <b>Lowest fare</b> : fastest ? <b>Fastest pickup</b> : null}
            </button>
          )
        })}
      </div>
    </section>
  )
}
