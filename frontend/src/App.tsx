import { useState, useEffect, useRef, useCallback } from 'react'
import { api, SessionState, StatusResponse } from './api'

// ─── Styles (inline, no external CSS deps) ───────────────────────────────────
const C = {
  bg: '#0f172a', card: '#1e293b', border: '#334155',
  accent: '#6366f1', green: '#22c55e', amber: '#f59e0b',
  red: '#ef4444', text: '#e2e8f0', muted: '#94a3b8',
  input: '#0f172a',
}

const style = {
  root: { display: 'flex', flexDirection: 'column' as const, height: '100vh', background: C.bg, color: C.text, fontFamily: 'system-ui, sans-serif', fontSize: 14 },
  banner: (hasKey: boolean) => ({ background: hasKey ? '#14532d' : '#78350f', color: '#fff', padding: '8px 16px', fontSize: 13, display: 'flex', alignItems: 'center', gap: 8 }),
  header: { background: C.card, borderBottom: `1px solid ${C.border}`, padding: '10px 20px', display: 'flex', alignItems: 'center', gap: 16 },
  body: { display: 'flex', flex: 1, overflow: 'hidden' },
  col: { display: 'flex', flexDirection: 'column' as const, overflow: 'hidden' },
  panel: { background: C.card, borderRadius: 8, border: `1px solid ${C.border}`, margin: 8, padding: 12, display: 'flex', flexDirection: 'column' as const },
  panelTitle: { fontSize: 11, fontWeight: 700, letterSpacing: '0.08em', color: C.muted, textTransform: 'uppercase' as const, marginBottom: 8 },
  btn: (color?: string) => ({
    background: color || C.accent, color: '#fff', border: 'none', borderRadius: 6,
    padding: '6px 12px', cursor: 'pointer', fontSize: 13, fontWeight: 600,
  }),
  input: { background: C.input, border: `1px solid ${C.border}`, borderRadius: 6, color: C.text, padding: '7px 10px', fontSize: 13, width: '100%', outline: 'none' },
  bubble: (agent: boolean) => ({
    background: agent ? C.card : C.accent, color: C.text,
    borderRadius: agent ? '4px 16px 16px 16px' : '16px 4px 16px 16px',
    padding: '8px 12px', maxWidth: '90%', marginBottom: 8, fontSize: 13,
    alignSelf: agent ? 'flex-start' : 'flex-end',
    border: `1px solid ${C.border}`, whiteSpace: 'pre-wrap' as const,
    wordBreak: 'break-word' as const,
  }),
  tag: (color: string) => ({ background: color + '22', color, border: `1px solid ${color}44`, borderRadius: 4, padding: '1px 6px', fontSize: 11, fontWeight: 700 }),
  badge: (color: string) => ({ background: color, color: '#fff', borderRadius: 4, padding: '2px 7px', fontSize: 11, fontWeight: 700, display: 'inline-block' }),
}

// ─── Persona quick-select ─────────────────────────────────────────────────────
const PERSONAS = [
  { name: 'Ramesh', phone: '+919810000001', lang: 'Hindi', color: '#f59e0b', isNew: false },
  { name: 'Lakshmi', phone: '+919810000002', lang: 'Tamil', color: '#8b5cf6', isNew: false },
  { name: 'Vishal', phone: '+919810000003', lang: 'Hinglish', color: '#06b6d4', isNew: false },
  { name: 'New Caller', phone: '+919810099999', lang: 'Hindi', color: '#10b981', isNew: true },
]

// ─── Utility ─────────────────────────────────────────────────────────────────
function langBadge(lang: string) {
  const map: Record<string, string> = { hi: '#f59e0b', hinglish: '#06b6d4', ta: '#8b5cf6' }
  const label: Record<string, string> = { hi: 'HI', hinglish: 'Hinglish', ta: 'TA' }
  return <span style={style.badge(map[lang] || C.muted)}>{label[lang] || lang.toUpperCase()}</span>
}

function stateBadge(state: string) {
  const color = state === 'completed' ? C.green : state.includes('flow') ? C.accent : state.includes('resume') ? C.amber : C.muted
  return <span style={style.badge(color)}>{state}</span>
}

// ─── Main App ─────────────────────────────────────────────────────────────────
export default function App() {
  const [status, setStatus] = useState<StatusResponse | null>(null)
  const [dashboard, setDashboard] = useState<any>(null)
  const [session, setSession] = useState<SessionState | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Array<{ role: 'agent' | 'caller'; text: string }>>([])
  const [inputText, setInputText] = useState('')
  const [confidence, setConfidence] = useState(0.9)
  const [isObscured, setIsObscured] = useState(false)
  const [callActive, setCallActive] = useState(false)
  const [selectedPersona, setSelectedPersona] = useState(PERSONAS[0])
  const [customPhone, setCustomPhone] = useState('+919810099999')
  const [silenceCount, setSilenceCount] = useState(0)
  const [interruptLatency, setInterruptLatency] = useState<number | null>(null)
  const [lastReceipt, setLastReceipt] = useState<any>(null)
  const chatRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const refreshDashboard = useCallback(() => {
    api.getDashboard().then(setDashboard).catch(() => {})
  }, [])

  useEffect(() => {
    api.getStatus().then(setStatus).catch(() => {})
    refreshDashboard()
    const id = setInterval(refreshDashboard, 2500)
    return () => clearInterval(id)
  }, [refreshDashboard])

  useEffect(() => {
    if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight
  }, [messages])

  const addMsg = (role: 'agent' | 'caller', text: string) => {
    setMessages(m => [...m, { role, text }])
  }

  const startCall = async () => {
    setMessages([])
    setLastReceipt(null)
    setSilenceCount(0)
    setInterruptLatency(null)
    const phoneToCall = selectedPersona.isNew ? customPhone : selectedPersona.phone
    const r = await api.startCall(phoneToCall)
    setSessionId(r.session_id)
    setSession(r.session)
    setCallActive(true)
    addMsg('agent', r.reply)
    setTimeout(() => inputRef.current?.focus(), 100)
  }

  const endCall = () => {
    setCallActive(false)
    setSessionId(null)
    setSession(null)
  }

  const sendTurn = async () => {
    if (!sessionId || !inputText.trim()) return
    const text = inputText.trim()
    setInputText('')
    addMsg('caller', `${text}${isObscured ? ' [obscured]' : ''}${confidence < 0.7 ? ` [conf:${confidence}]` : ''}`)
    const r = await api.sendTurn(sessionId, text, confidence, isObscured)
    setSession(r.session)
    addMsg('agent', r.reply)
    if (r.receipt) { setLastReceipt(r.receipt); refreshDashboard() }
    if (r.call_ended) { endCall(); refreshDashboard() }
  }

  const sendSilence = async () => {
    if (!sessionId) return
    const r = await api.sendSilence(sessionId)
    setSilenceCount(c => c + 1)
    addMsg('agent', `[5s SILENCE] ${r.reply}`)
    setSession(r.session)
    if (r.call_ended) { endCall(); refreshDashboard() }
  }

  const sendDrop = async () => {
    if (!sessionId) return
    await api.sendDrop(sessionId)
    addMsg('agent', '[CALL DROPPED — state saved 30 min]')
    endCall()
    refreshDashboard()
  }

  const sendInterrupt = async () => {
    if (!sessionId) return
    const t0 = performance.now()
    await api.sendInterrupt(sessionId)
    const lat = Math.round(performance.now() - t0)
    setInterruptLatency(lat)
    addMsg('agent', `[INTERRUPT — latency ${lat}ms]`)
  }

  const doReset = async () => {
    endCall()
    setMessages([])
    setLastReceipt(null)
    await api.reset()
    refreshDashboard()
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendTurn() }
  }

  const smsByPhone = dashboard?.sms_by_caller || {}
  const receipts: any[] = dashboard?.receipts || []
  const drafts: any[] = dashboard?.ration_drafts || []
  const callbacks: any[] = dashboard?.callbacks || []

  // Ensure all registered personas + any other callers with SMS show up in the simulator
  const activeSmsPhones = Object.keys(smsByPhone)
  const displaySmsCallers = PERSONAS.map(p => ({
    name: p.name,
    phone: p.isNew ? customPhone : p.phone,
    lang: p.lang,
    color: p.color,
  }))
  // Also append any phone numbers from DB that aren't already listed
  activeSmsPhones.forEach(ph => {
    if (!displaySmsCallers.some(c => c.phone === ph)) {
      displaySmsCallers.push({
        name: smsByPhone[ph].caller_name || 'Caller',
        phone: ph,
        lang: smsByPhone[ph].language?.toUpperCase() || 'SMS',
        color: '#10b981',
      })
    }
  })

  return (
    <div style={style.root}>
      {/* Key status banner */}
      {status && (
        <div style={style.banner(status.gemini_configured)}>
          <span>{status.gemini_configured ? '🟢' : '🟡'}</span>
          <span style={{ fontWeight: 700 }}>
            {status.gemini_configured ? 'Voice Mode Ready' : 'Text Simulation Mode'}
          </span>
          {status.banner_text && <span style={{ color: '#fde68a' }}>— {status.banner_text}</span>}
          {status.twilio_configured && <span style={{ marginLeft: 'auto', color: '#86efac' }}>✓ Twilio Connected</span>}
          {!status.twilio_configured && <span style={{ marginLeft: 'auto', color: '#fca5a5' }}>Twilio not configured</span>}
        </div>
      )}

      {/* Header */}
      <div style={style.header}>
        <span style={{ fontSize: 20, fontWeight: 800, color: C.accent }}>🎙 BolAI</span>
        <span style={{ color: C.muted, fontSize: 13 }}>Native-Language Voice Agent — Indirapuram, Ghaziabad (Pure-Python State Machine)</span>
        <button style={{ ...style.btn(C.red), marginLeft: 'auto', fontSize: 11 }} onClick={doReset}>
          Reset Demo
        </button>
      </div>

      {/* Body */}
      <div style={style.body}>

        {/* Left: Call Simulator */}
        <div style={{ ...style.col, width: 370, minWidth: 330, borderRight: `1px solid ${C.border}` }}>
          {/* Persona picker */}
          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={style.panelTitle}>Caller Persona</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' as const }}>
              {PERSONAS.map(p => (
                <button
                  key={p.phone}
                  style={{
                    ...style.btn(p.name === selectedPersona.name ? p.color : C.border),
                    color: p.name === selectedPersona.name ? '#fff' : C.muted,
                    border: `1px solid ${p.color}`,
                    fontSize: 12,
                  }}
                  onClick={() => { setSelectedPersona(p); if (!callActive) {} }}
                >
                  {p.name} <span style={{ opacity: 0.7, fontSize: 10 }}>{p.lang}</span>
                </button>
              ))}
            </div>
            {selectedPersona.isNew ? (
              <div style={{ marginTop: 8 }}>
                <input
                  style={{ ...style.input, fontSize: 12, padding: '4px 8px' }}
                  value={customPhone}
                  onChange={e => setCustomPhone(e.target.value)}
                  placeholder="Enter custom phone e.g. +919810099999"
                />
              </div>
            ) : (
              <div style={{ marginTop: 8, fontSize: 11, color: C.muted }}>
                {selectedPersona.phone}
              </div>
            )}
          </div>

          {/* Call controls */}
          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={style.panelTitle}>Call Controls</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' as const }}>
              {!callActive ? (
                <button style={style.btn(C.green)} onClick={startCall}>📞 Start / Redial</button>
              ) : (
                <>
                  <button style={style.btn(C.red)} onClick={sendDrop}>📵 Drop Call</button>
                  <button style={style.btn(C.amber)} onClick={sendSilence}>⏱ 5s Silence</button>
                  <button style={style.btn('#334155')} onClick={sendInterrupt}>✋ Interrupt</button>
                </>
              )}
            </div>

            {/* Confidence / Obscured controls */}
            {callActive && (
              <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column' as const, gap: 6 }}>
                <label style={{ fontSize: 11, color: C.muted }}>
                  Confidence: <strong style={{ color: confidence < 0.7 ? C.red : C.green }}>{confidence.toFixed(2)}</strong>
                </label>
                <input type="range" min="0" max="1" step="0.05" value={confidence}
                  onChange={e => setConfidence(parseFloat(e.target.value))}
                  style={{ width: '100%' }} />
                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                  <input type="checkbox" checked={isObscured} onChange={e => setIsObscured(e.target.checked)} />
                  <span style={{ color: isObscured ? C.red : C.muted }}>
                    🔇 Simulate Obscured Audio (conf=0.4)
                  </span>
                </label>
              </div>
            )}

            {/* Stats */}
            <div style={{ marginTop: 8, display: 'flex', gap: 12, flexWrap: 'wrap' as const }}>
              {silenceCount > 0 && <span style={style.tag(C.amber)}>Silence #{silenceCount}</span>}
              {interruptLatency !== null && (
                <span style={style.tag(interruptLatency < 300 ? C.green : C.red)}>
                  Interrupt {interruptLatency}ms {interruptLatency < 300 ? '✓' : '✗ >300ms'}
                </span>
              )}
            </div>
          </div>

          {/* Chat transcript */}
          <div style={{ ...style.panel, flex: 1, overflow: 'hidden' }}>
            <div style={style.panelTitle}>Conversation — {selectedPersona.name}</div>
            <div ref={chatRef} style={{ flex: 1, overflowY: 'auto' as const, display: 'flex', flexDirection: 'column' as const, paddingRight: 4 }}>
              {messages.length === 0 && (
                <div style={{ color: C.muted, fontSize: 12, textAlign: 'center', marginTop: 20 }}>
                  Press "Start / Redial" to begin a call
                </div>
              )}
              {messages.map((m, i) => (
                <div key={i} style={{ display: 'flex', flexDirection: 'column' as const, alignItems: m.role === 'agent' ? 'flex-start' : 'flex-end' }}>
                  <div style={{ fontSize: 10, color: C.muted, marginBottom: 2, paddingLeft: m.role === 'agent' ? 4 : 0, paddingRight: m.role !== 'agent' ? 4 : 0 }}>
                    {m.role === 'agent' ? '🤖 Agent' : `👤 ${selectedPersona.name}`}
                  </div>
                  <div style={style.bubble(m.role === 'agent')}>{m.text}</div>
                </div>
              ))}
            </div>
            {/* Input */}
            {callActive && (
              <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
                <input ref={inputRef} style={style.input} value={inputText}
                  onChange={e => setInputText(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder={`Say something as ${selectedPersona.name}…`} />
                <button style={style.btn()} onClick={sendTurn}>Send</button>
              </div>
            )}
          </div>
        </div>

        {/* Centre: Live status + SMS Simulator */}
        <div style={{ ...style.col, flex: 1, minWidth: 0 }}>

          {/* Live-call status */}
          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={style.panelTitle}>Live Call Status</div>
            {session ? (
              <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' as const, fontSize: 12 }}>
                <div><span style={{ color: C.muted }}>State: </span>{stateBadge(session.state)}</div>
                <div><span style={{ color: C.muted }}>Lang: </span>{langBadge(session.language)}</div>
                <div><span style={{ color: C.muted }}>Step: </span><code style={{ background: '#0f172a', padding: '2px 6px', borderRadius: 4 }}>{session.sub_step}</code></div>
                {session.pickup && <div><span style={{ color: C.muted }}>Pickup: </span><strong>{session.pickup}</strong></div>}
                {session.destination && <div><span style={{ color: C.muted }}>Drop: </span><strong>{session.destination}</strong></div>}
                {session.ride_type && <div><span style={{ color: C.muted }}>Ride: </span><strong>{session.ride_type}</strong></div>}
                {session.restaurant && <div><span style={{ color: C.muted }}>Restaurant: </span><strong>{session.restaurant}</strong></div>}
                {session.delivery_address && <div><span style={{ color: C.muted }}>Address: </span><strong>{session.delivery_address}</strong></div>}
                {session.booking_committed && <div><span style={style.tag(C.green)}>✓ Booked</span></div>}
                {(session as any).food_ordered && <div><span style={style.tag(C.green)}>✓ Ordered</span></div>}
                {session.silence_timeout_count > 0 && <div><span style={style.tag(C.amber)}>Silence ×{session.silence_timeout_count}</span></div>}
              </div>
            ) : (
              <div style={{ color: C.muted, fontSize: 12 }}>No active call. Select a caller and click "Start / Redial".</div>
            )}
          </div>

          {/* SMS Simulator Panel */}
          <div style={{ ...style.panel, flex: 1, overflow: 'hidden' }}>
            <div style={style.panelTitle}>📱 SMS Simulator (In Caller's Language & Exact Digits)</div>
            <div style={{ display: 'flex', gap: 8, flex: 1, overflow: 'hidden' }}>
              {displaySmsCallers.map(p => {
                const callerSms = smsByPhone[p.phone]
                return (
                  <div key={p.phone} style={{ flex: 1, display: 'flex', flexDirection: 'column' as const, background: C.input, borderRadius: 8, padding: 8, overflow: 'hidden', border: `1px solid ${C.border}` }}>
                    <div style={{ fontSize: 11, fontWeight: 700, color: p.color, marginBottom: 6, display: 'flex', justifyContent: 'space-between' }}>
                      <span>{p.name} ({p.lang})</span>
                      <span style={{ color: C.muted, fontSize: 10 }}>{p.phone}</span>
                    </div>
                    <div style={{ flex: 1, overflowY: 'auto' as const }}>
                      {callerSms && callerSms.messages.length > 0 ? callerSms.messages.map((msg: any, i: number) => (
                        <div key={i} style={{ background: C.card, borderRadius: 8, padding: 8, marginBottom: 6, fontSize: 11, whiteSpace: 'pre-wrap' as const, border: `1px solid ${C.border}` }}>
                          {msg.body}
                          <div style={{ color: C.muted, fontSize: 9, marginTop: 4 }}>
                            {new Date(msg.created_at * 1000).toLocaleTimeString()}
                          </div>
                        </div>
                      )) : <div style={{ color: C.muted, fontSize: 11, textAlign: 'center', marginTop: 30 }}>No messages yet</div>}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        </div>

        {/* Right: Receipts, Drafts, Callbacks */}
        <div style={{ ...style.col, width: 340, minWidth: 280, borderLeft: `1px solid ${C.border}` }}>

          {/* Receipts */}
          <div style={{ ...style.panel, flex: 1, overflow: 'hidden' }}>
            <div style={style.panelTitle}>🧾 Receipts ({receipts.length})</div>
            <div style={{ flex: 1, overflowY: 'auto' as const }}>
              {receipts.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No receipts yet</div>}
              {receipts.map((r: any, i: number) => (
                <div key={i} style={{ background: C.input, borderRadius: 8, padding: 8, marginBottom: 8, fontSize: 11, border: `1px solid ${C.border}` }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                    <span style={style.badge(r.flow_type === 'ride' ? C.accent : r.flow_type === 'food' ? C.green : C.amber)}>
                      {r.flow_type}
                    </span>
                    <span style={{ color: C.muted, fontSize: 9 }}>{r.caller_name || r.caller_phone} · {r.language?.toUpperCase()}</span>
                  </div>
                  <div style={{ whiteSpace: 'pre-wrap' as const, color: C.text, lineHeight: 1.5 }}>{r.receipt_text}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Ration Drafts */}
          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={style.panelTitle}>📄 Ration Card Drafts ({drafts.length})</div>
            {drafts.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No drafts saved</div>}
            {drafts.slice(0, 3).map((d: any, i: number) => (
              <div key={i} style={{ fontSize: 11, background: C.input, borderRadius: 6, padding: 6, marginBottom: 6, border: `1px solid ${C.border}` }}>
                <div style={{ fontWeight: 700 }}>{d.full_name}</div>
                <div style={{ color: C.muted }}>Ref: {d.reference} · {d.status}</div>
                <div style={{ color: C.muted, fontSize: 10 }}>Card: {d.ration_card_number} · Helpline: {d.helpline}</div>
              </div>
            ))}
          </div>

          {/* Callbacks */}
          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={style.panelTitle}>📞 Callback Records ({callbacks.length})</div>
            {callbacks.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No callbacks</div>}
            {callbacks.slice(0, 5).map((cb: any, i: number) => (
              <div key={i} style={{ fontSize: 11, background: C.input, borderRadius: 6, padding: 6, marginBottom: 4, border: `1px solid ${C.border}` }}>
                <div style={{ color: C.amber, fontWeight: 700 }}>{cb.caller_name || cb.caller_phone}</div>
                <div style={{ color: C.muted }}>Step: {cb.pending_step} ({cb.reason})</div>
                <div style={{ color: C.muted, fontSize: 9 }}>Expires: {new Date(cb.expires_at * 1000).toLocaleTimeString()}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
