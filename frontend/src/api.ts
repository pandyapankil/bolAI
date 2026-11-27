const BASE = ''

export interface StatusResponse {
  gemini_configured: boolean
  twilio_configured: boolean
  mode: string
  banner_text: string
  callers: Array<{ name: string; phone: string; language: string }>
}

export interface SessionState {
  session_id: string
  caller_phone: string
  caller_name: string | null
  language: string
  state: string
  active_flow: string | null
  sub_step: string
  pickup: string | null
  destination: string | null
  ride_type: string | null
  booking_committed: boolean
  restaurant: string | null
  cart: any[]
  delivery_address: string | null
  paper_field_index: number
  silence_timeout_count: number
}

export interface TurnResponse {
  reply: string
  session: SessionState
  receipt: any | null
  sms: string | null
  ration_draft: any | null
  call_ended: boolean
}

export const api = {
  getStatus: (): Promise<StatusResponse> =>
    fetch(`${BASE}/api/status`).then(r => r.json()),

  getDashboard: (): Promise<any> =>
    fetch(`${BASE}/api/dashboard`).then(r => r.json()),

  startCall: (phone: string): Promise<{ session_id: string; reply: string; session: SessionState; is_redial: boolean }> =>
    fetch(`${BASE}/api/sim/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone }),
    }).then(r => r.json()),

  sendTurn: (session_id: string, text: string, confidence?: number, is_obscured?: boolean): Promise<TurnResponse> =>
    fetch(`${BASE}/api/sim/turn`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id, text, confidence, is_obscured: is_obscured ?? false }),
    }).then(r => r.json()),

  sendSilence: (session_id: string): Promise<any> =>
    fetch(`${BASE}/api/sim/silence`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id }),
    }).then(r => r.json()),

  sendDrop: (session_id: string): Promise<any> =>
    fetch(`${BASE}/api/sim/drop`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id }),
    }).then(r => r.json()),

  sendInterrupt: (session_id: string): Promise<any> =>
    fetch(`${BASE}/api/sim/interrupt`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id }),
    }).then(r => r.json()),

  reset: (): Promise<any> =>
    fetch(`${BASE}/api/reset`, { method: 'POST' }).then(r => r.json()),
}
