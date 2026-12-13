const BASE = ''

export interface StatusResponse {
  vertex_tts_selected: boolean
  vertex_asr_selected?: boolean
  vertex_live_selected?: boolean
  gemini_configured: boolean
  twilio_configured: boolean
  browser_voice_ready?: boolean
  handset_ready?: boolean
  enable_real_sms?: boolean
  mode: string
  banner_text: string
  languages_supported?: string[]
  speech_providers?: any[]
  packs?: any[]
  fulfillment_mode?: string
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
  preferred_vehicle?: string | null
  max_budget?: number | null
  ride_priority?: string | null
  excluded_providers?: string[]
  ride_provider: string
  ride_options: Array<{ provider: string; type: 'auto' | 'car'; fare: number; eta_minutes: number }>
  booking_committed: boolean
  restaurant: string | null
  cart: any[]
  delivery_address: string | null
  food_ordered?: boolean
  paper_field_index: number
  paperwork_done?: boolean
  active_pack_id?: string | null
  pack_slots?: Record<string, any>
  pack_committed?: boolean
  silence_timeout_count: number
}

export interface GuardrailEvent {
  kind: string
  label: string
  detail: string
}

export interface TurnResponse {
  reply: string
  session: SessionState
  receipt: any | null
  sms: string | null
  ration_draft: any | null
  call_ended: boolean
  guardrail?: GuardrailEvent | null
}

export const api = {
  getStatus: (): Promise<StatusResponse> =>
    fetch(`${BASE}/api/status`).then(r => r.json()),

  getDashboard: async (phone?: string, sessionToken?: string | null): Promise<any> => {
    const qs = phone ? `?phone=${encodeURIComponent(phone)}` : ''
    const headers: Record<string, string> = {}
    if (sessionToken) headers['X-Session-Token'] = sessionToken
    const r = await fetch(`${BASE}/api/dashboard${qs}`, { headers })
    if (!r.ok) {
      const err: any = new Error(`Dashboard error ${r.status}`)
      err.status = r.status
      throw err
    }
    return r.json()
  },

  startCall: (phone: string, caller_name?: string): Promise<{ session_id: string; session_token: string; reply: string; session: SessionState; is_redial: boolean }> =>
    fetch(`${BASE}/api/sim/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone, caller_name }),
    }).then(r => r.json()),

  sendTurn: (session_id: string, text: string, confidence?: number, is_obscured?: boolean, input_source: string = 'voice'): Promise<TurnResponse> =>
    fetch(`${BASE}/api/sim/turn`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id, text, confidence, is_obscured: is_obscured ?? false, input_source }),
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

  transcribeAudio: async (blob: Blob, language: string, signal?: AbortSignal): Promise<{ text: string; confidence?: number; is_obscured?: boolean; model?: string; provider?: string; audio_bytes?: number }> => {
    const ext = blob.type.includes('ogg') ? 'ogg' : blob.type.includes('mp4') ? 'mp4' : blob.type.includes('wav') ? 'wav' : 'webm'
    const fd = new FormData()
    fd.append('audio', blob, `utterance.${ext}`)
    fd.append('language', language)
    const res = await fetch(`${BASE}/api/voice/transcribe`, { method: 'POST', body: fd, signal })
    if (!res.ok) {
      const err: any = new Error(`Transcription failed (HTTP ${res.status})`)
      err.status = res.status
      throw err
    }
    return res.json()
  },

  speakText: async (text: string, language: string, signal?: AbortSignal): Promise<Blob> => {
    const res = await fetch(`${BASE}/api/voice/speak`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language }),
      signal,
    })
    if (!res.ok) throw new Error('Speech synthesis failed')
    return res.blob()
  },

  reset: (): Promise<any> =>
    fetch(`${BASE}/api/reset`, { method: 'POST' }).then(r => r.json()),
}
