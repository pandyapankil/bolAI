import { useState, useEffect, useRef, useCallback } from 'react'
import { api, GuardrailEvent, SessionState, StatusResponse } from './api'
import { RideFares } from './RideFares'

// ─── Styles ───────────────────────────────────────────────────────────────────
const C = {
  bg: '#F6F3EC', card: '#FFFFFF', border: '#E2DBD0',
  accent: '#EFEAE0', primaryBtn: '#18181B', primaryInk: '#FFFFFF',
  brand: '#C2410C',
  slate: '#475569', green: '#15803D', amber: '#B45309',
  red: '#B91C1C', text: '#161618', muted: '#57534E',
  input: '#FFFFFF', subCard: '#FAF8F4',
  dangerSurface: '#FEF2F2', dangerBorder: '#F87171', dangerInk: '#991B1B',
}

const FONT_STACK = "'Inter', 'Noto Sans Devanagari', 'Noto Sans Tamil', system-ui, -apple-system, sans-serif"

const style = {
  root: { fontFamily: FONT_STACK },
  banner: (_hasVoice: boolean) => ({
    background: '#EFEAE0', color: C.text, borderBottom: `1px solid ${C.border}`,
    padding: '5px 16px', fontSize: 11.5, display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const, flexShrink: 0,
  }),
  header: { background: '#FFFFFF', borderBottom: `1px solid ${C.border}`, padding: '7px 16px', display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const, flexShrink: 0 },
  body: { },
  col: { },
  panel: { background: C.card, borderRadius: 7, border: `1px solid ${C.border}`, margin: 0, padding: '8px 10px', display: 'flex', flexDirection: 'column' as const },
  panelTitle: { fontSize: 10.5, fontWeight: 600, letterSpacing: '0.07em', color: C.muted, textTransform: 'uppercase' as const, marginBottom: 6 },
  btn: (color?: string, textColor?: string) => ({
    background: color || C.primaryBtn,
    color: textColor || (color === C.accent || color === '#FFFFFF' ? C.text : C.primaryInk),
    border: `1px solid ${color === C.accent || color === '#FFFFFF' ? '#D5CEC2' : (color || C.primaryBtn)}`,
    borderRadius: 6,
    padding: '5px 11px', cursor: 'pointer', fontSize: 12, fontWeight: 600,
  }),
  input: { background: C.input, border: '1px solid #D5CEC2', borderRadius: 6, color: C.text, padding: '7px 10px', fontSize: 13, width: '100%', outline: 'none' },
  bubble: (agent: boolean) => ({
    background: agent ? '#FFFFFF' : '#EAE2D4', color: C.text,
    borderRadius: agent ? '4px 12px 12px 12px' : '12px 4px 12px 12px',
    padding: '8px 11px', maxWidth: '90%', marginBottom: 7, fontSize: 13, lineHeight: 1.48,
    alignSelf: agent ? 'flex-start' : 'flex-end',
    border: `1px solid ${agent ? C.border : '#D5C9B6'}`, whiteSpace: 'pre-wrap' as const,
    wordBreak: 'break-word' as const,
  }),
  tag: (color: string) => ({ background: color + '14', color, border: `1px solid ${color}3D`, borderRadius: 4, padding: '2px 7px', fontSize: 11, fontWeight: 600 }),
  badge: (color: string, ink?: string) => ({ background: color + '16', color: ink || color, border: `1px solid ${color}45`, borderRadius: 4, padding: '2px 7px', fontSize: 11, fontWeight: 600, display: 'inline-block' }),
}

// ─── Personas & Quick Utterances ──────────────────────────────────────────────
const PERSONAS = [
  {
    name: 'Ramesh', phone: '+919810000001', lang: 'Hindi', color: '#f59e0b', isNew: false,
    samples: ['Auto book karna hai', 'Mandir', 'Railway Station', 'Auto', 'Haan', 'ration card renew karna hai'],
  },
  {
    name: 'Lakshmi', phone: '+919810000002', lang: 'Tamil', color: '#8b5cf6', isNew: false,
    samples: ['வணக்கம்… khana order karna hai', 'தமிழில் பேசுங்கள்', 'Mandir', 'Sharmaji Ka Dhaba', '1 thali', 'haan', 'Sai Baba Mandir', 'ஆம்'],
  },
  {
    name: 'Vishal', phone: '+919810000003', lang: 'Hinglish', color: '#06b6d4', isNew: false,
    samples: ['Ride chahiye, ghar se', 'Mandir', 'Metro', 'Metro nahi, Railway Station', 'Auto', 'Haan'],
  },
  {
    name: 'New Caller', phone: '+919810099999', lang: 'Hindi', color: C.green, isNew: true,
    samples: ['Sunita', 'Auto book karna hai', 'Mandir', 'Station', 'Car', 'Haan'],
  },
]

const VAD_SILENCE_STOP_MS = 1100
const VAD_MAX_UTTERANCE_MS = 20000
const VAD_NO_SPEECH_IDLE_MS = 6500
const AUTO_LISTEN_ECHO_GUARD_MS = 450
const VAD_MIN_SPEECH_FRAMES = 2
const VAD_MIN_AUTO_BLOB_BYTES = 1200

function bcp47ForLang(lang: string): string {
  if (lang === 'ta') return 'ta-IN'
  if (lang === 'mr') return 'mr-IN'
  if (lang === 'hinglish') return 'en-IN'
  return 'hi-IN'
}

function spaceAlnumChars(code: string): string {
  return code
    .trim()
    .split(/[\s-]+/)
    .map(part => part.split('').join(' '))
    .join(', ')
}

const HINDI_0_99 = [
  'शून्य', 'एक', 'दो', 'तीन', 'चार', 'पांच', 'छह', 'सात', 'आठ', 'नौ',
  'दस', 'ग्यारह', 'बारह', 'तेरह', 'चौदह', 'पंद्रह', 'सोलह', 'सत्रह', 'अठारह', 'उन्नीस',
  'बीस', 'इक्कीस', 'बाईस', 'तेईस', 'चौबीस', 'पच्चीस', 'छब्बीस', 'सत्ताईस', 'अट्ठाईस', 'उनतीस',
  'तीस', 'इकतीस', 'बत्तीस', 'तैंतीस', 'चौंतीस', 'पैंतीस', 'छत्तीस', 'सैंतीस', 'अड़तीस', 'उनतालीस',
  'चालीस', 'इकतालीस', 'बयालीस', 'तैंतीस', 'चवालीस', 'पैंतालीस', 'छियालीस', 'सैंतालीस', 'अड़तालीस', 'उनचास',
  'पचास', 'इक्यावन', 'बावन', 'तिरेपन', 'चौवन', 'पचपन', 'छप्पन', 'सत्तावन', 'अट्ठावन', 'उनसठ',
  'साठ', 'इकसठ', 'बासठ', 'तिरेसठ', 'चौंसठ', 'पैंसठ', 'छियासठ', 'सड़सठ', 'अड़सठ', 'उनहत्तर',
  'सत्तर', 'इकहत्तर', 'बहत्तर', 'तिहत्तर', 'चौहत्तर', 'पचहत्तर', 'छिहत्तर', 'सतहत्तर', 'अठहत्तर', 'उनासी',
  'अस्सी', 'इक्यासी', 'बयासी', 'तिरासी', 'चौरासी', 'पचासी', 'छियासी', 'सत्तासी', 'अट्ठासी', 'नवासी',
  'नब्बे', 'इक्यानवे', 'बानवे', 'तिरानवे', 'चौरानवे', 'पचानवे', 'छियानवे', 'सत्तानवे', 'अट्ठानवे', 'निन्यानवे',
]
HINDI_0_99[43] = 'तैंतालीस'

const TAMIL_DIGITS = ['பூஜ்ஜியம்', 'ஒன்று', 'இரண்டு', 'மூன்று', 'நான்கு', 'ஐந்து', 'ஆறு', 'ஏழு', 'எட்டு', 'ஒன்பது']
const TAMIL_0_19 = [
  ...TAMIL_DIGITS,
  'பத்து', 'பதினொன்று', 'பன்னிரண்டு', 'பதின்மூன்று', 'பதினான்கு',
  'பதினைந்து', 'பதினாறு', 'பதினேழு', 'பதினெட்டு', 'பத்தொன்பது',
]
const TAMIL_TENS_EXACT: Record<number, string> = {
  2: 'இருபது', 3: 'முப்பது', 4: 'நாற்பது', 5: 'ஐம்பது', 6: 'அறுபது', 7: 'எழுபது', 8: 'எண்பது', 9: 'தொண்ணூறு',
}
const TAMIL_TENS_PREFIX: Record<number, string> = {
  2: 'இருபத்து', 3: 'முப்பத்து', 4: 'நாற்பத்து', 5: 'ஐம்பத்து', 6: 'அறுபத்து', 7: 'எழுபத்து', 8: 'எண்பத்து', 9: 'தொண்ணூற்று',
}
const TAMIL_HUNDREDS_EXACT: Record<number, string> = {
  1: 'நூறு', 2: 'இருநூறு', 3: 'முந்நூறு', 4: 'நானூறு', 5: 'ஐந்நூறு', 6: 'அறுநூறு', 7: 'எழுநூறு', 8: 'எண்ணூறு', 9: 'தொள்ளாயிரம்',
}
const TAMIL_HUNDREDS_PREFIX: Record<number, string> = {
  1: 'நூற்று', 2: 'இருநூற்று', 3: 'முந்நூற்று', 4: 'நானூற்று', 5: 'ஐந்நூற்று', 6: 'அறுநூற்று', 7: 'எழுநூற்று', 8: 'எண்ணூற்று', 9: 'தொள்ளாயிரத்து',
}
const ENGLISH_0_19 = [
  'zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
  'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen',
]
const ENGLISH_TENS = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety']

function numToHindi(n: number): string {
  if (n < 100) return HINDI_0_99[n] ?? String(n)
  if (n < 1000) {
    const h = Math.floor(n / 100), rem = n % 100
    return rem === 0 ? `${HINDI_0_99[h]} सौ` : `${HINDI_0_99[h]} सौ ${numToHindi(rem)}`
  }
  if (n < 100000) {
    const t = Math.floor(n / 1000), rem = n % 1000
    return rem === 0 ? `${numToHindi(t)} हज़ार` : `${numToHindi(t)} हज़ार ${numToHindi(rem)}`
  }
  return String(n).split('').map(c => HINDI_0_99[Number(c)]).join(' ')
}

function numToTamil(n: number): string {
  if (n < 20) return TAMIL_0_19[n] ?? String(n)
  if (n < 100) {
    const t = Math.floor(n / 10), rem = n % 10
    return rem === 0 ? TAMIL_TENS_EXACT[t] : `${TAMIL_TENS_PREFIX[t]} ${TAMIL_0_19[rem]}`
  }
  if (n < 1000) {
    const h = Math.floor(n / 100), rem = n % 100
    return rem === 0 ? TAMIL_HUNDREDS_EXACT[h] : `${TAMIL_HUNDREDS_PREFIX[h]} ${numToTamil(rem)}`
  }
  return String(n).split('').map(c => TAMIL_DIGITS[Number(c)]).join(' ')
}

function numToEnglish(n: number): string {
  if (n < 20) return ENGLISH_0_19[n] ?? String(n)
  if (n < 100) {
    const t = Math.floor(n / 10), rem = n % 10
    return rem === 0 ? ENGLISH_TENS[t] : `${ENGLISH_TENS[t]} ${ENGLISH_0_19[rem]}`
  }
  if (n < 1000) {
    const h = Math.floor(n / 100), rem = n % 100
    return rem === 0 ? `${ENGLISH_0_19[h]} hundred` : `${ENGLISH_0_19[h]} hundred ${numToEnglish(rem)}`
  }
  return String(n).split('').map(c => ENGLISH_0_19[Number(c)]).join(' ')
}

const MARATHI_DIGITS = ['शून्य', 'एक', 'दोन', 'तीन', 'चार', 'पाच', 'सहा', 'सात', 'आठ', 'नऊ']

function numToWordsForLang(n: number, lang: string): string {
  if (lang === 'ta') return numToTamil(n)
  if (lang === 'hinglish') return numToEnglish(n)
  return numToHindi(n)
}

function digitToWordForLang(d: string, lang: string): string {
  const i = Number(d)
  if (lang === 'ta') return TAMIL_DIGITS[i] ?? d
  if (lang === 'mr') return MARATHI_DIGITS[i] ?? d
  if (lang === 'hinglish') return ENGLISH_0_19[i] ?? d
  return HINDI_0_99[i] ?? d
}

function cleanTextForSpeech(text: string, lang: string = 'hi'): string {
  let out = text
    .replace(/\[SMS Receipt\]/gi, '')
    .replace(/\[DEMO Receipt\]/gi, '')
  if (lang === 'ta') {
    out = out
      .replace(/\btwo roti\b/gi, 'இரண்டு ரொட்டி')
      .replace(/\bcurd rice\b/gi, 'தயிர் சாதம்')
      .replace(/\bpani puri\b/gi, 'பானி பூரி')
      .replace(/\baloo tikki\b/gi, 'ஆலு டிக்கி')
      .replace(/\bthali\b/gi, 'தாலி')
      .replace(/\bdosa\b/gi, 'தோசை')
      .replace(/\bidli\b/gi, 'இட்லி')
      .replace(/\bsamosa\b/gi, 'சமோசா')
      .replace(/\bdal\b/gi, 'தால்')
      .replace(/\bAuto\b/gi, 'ஆட்டோ')
      .replace(/\bCar\b/gi, 'கார்')
      .replace(/\bDriver\b/gi, 'ஓட்டுநர்')
      .replace(/\bOrder\b/gi, 'ஆர்டர்')
      .replace(/\bconfirm\b/gi, 'உறுதி')
      .replace(/\bDelivery\b/gi, 'டெலிவரி')
  }

  const rupeeUnit = (lang === 'hi' || lang === 'mr') ? 'रुपये' : lang === 'ta' ? 'ரூபாய்' : 'rupees'
  const minuteUnit = lang === 'mr' ? 'मिनिटे' : lang === 'hi' ? 'मिनट' : lang === 'ta' ? 'நிமிடம்' : 'minutes'

  return out
    .replace(/\b[A-Z]{2}\d{1,2}\s+[A-Z]{1,3}\s+\d{3,4}\b/g, m => spaceAlnumChars(m))
    .replace(/\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b/g, m => spaceAlnumChars(m))
    .replace(/₹\s*(\d+)/g, (_, num) => `${numToWordsForLang(Number(num), lang)} ${rupeeUnit}`)
    .replace(/\b(\d+)\s*minutes?\b/gi, (_, num) => `${numToWordsForLang(Number(num), lang)} ${minuteUnit}`)
    .replace(/\b(\d+)x\b/gi, (_, num) => numToWordsForLang(Number(num), lang))
    .replace(/\b\d{2,}\b/g, m => numToWordsForLang(Number(m), lang))
    .replace(/\b\d\b/g, m => digitToWordForLang(m, lang))
    .replace(/\n+/g, '. ')
    .replace(/\s{2,}/g, ' ')
    .trim()
}

function langBadge(lang: string) {
  const label: Record<string, string> = { hi: 'HI', hinglish: 'Hinglish', ta: 'TA', mr: 'MR' }
  return <span style={style.badge('#475569', C.text)}>{label[lang] || lang.toUpperCase()}</span>
}

function stateBadge(state: string) {
  const color = state === 'completed' ? C.green : state.includes('resume') ? C.amber : '#475569'
  const ink = state === 'completed' ? '#065F46' : state.includes('resume') ? '#92400E' : C.text
  return <span style={style.badge(color, ink)}>{state}</span>
}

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
  const [replyLatency, setReplyLatency] = useState<{
    vadTailMs: number
    asrMs: number
    dialogueMs: number
    ttsPlayMs: number
    firstAudibleMs: number
  } | null>(null)
  const [lastGuardrail, setLastGuardrail] = useState<GuardrailEvent | null>(null)
  const [callElapsedSec, setCallElapsedSec] = useState(0)

  // Real browser voice states
  const [speechRate, setSpeechRate] = useState(0.85)
  const [ttsEnabled, setTtsEnabled] = useState(true)
  const [autoSilenceEnabled, setAutoSilenceEnabled] = useState(true)
  const [cloudVoiceEnabled, setCloudVoiceEnabled] = useState(true)
  const [cloudAsrEnabled, setCloudAsrEnabled] = useState(
    () => new URLSearchParams(window.location.search).get('mic') !== 'browser'
  )
  const [asrFallbackOffer, setAsrFallbackOffer] = useState(false)
  const [handsFreeMic, setHandsFreeMic] = useState(false)
  const [showQaTools, setShowQaTools] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [isListening, setIsListening] = useState(false)
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [micLevel, setMicLevel] = useState(0)
  const [vadSpeechDetected, setVadSpeechDetected] = useState(false)
  const [interimText, setInterimText] = useState('')
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const [silenceCountdownMs, setSilenceCountdownMs] = useState<number | null>(null)
  const [micDiagnostics, setMicDiagnostics] = useState<{
    durationMs: number
    audioSize: number
    speechDetected: boolean
    asrProvider: string
    asrStatus: string
    confidence: number | null
    obscured: boolean
    failureReason: string
  } | null>(null)

  const chatRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const recognitionRef = useRef<any>(null)
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const mediaStreamRef = useRef<MediaStream | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const vadIntervalRef = useRef<number | null>(null)
  const autoListenTimerRef = useRef<number | null>(null)
  const vadHasSpokenRef = useRef<boolean>(false)
  const vadSpeechFramesRef = useRef<number>(0)
  const vadStartAtRef = useRef<number>(0)
  const manualMicStopRef = useRef<boolean>(false)
  const lastSpeechAtRef = useRef<number>(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const audioUrlRef = useRef<string | null>(null)
  const speakAbortRef = useRef<AbortController | null>(null)
  const asrAbortRef = useRef<AbortController | null>(null)
  const speechGenRef = useRef<number>(0)
  const captureGenRef = useRef<number>(0)
  const silenceTimerRef = useRef<number | null>(null)
  const silenceIntervalRef = useRef<number | null>(null)
  const sessionIdRef = useRef<string | null>(null)
  const sessionTokenRef = useRef<string | null>(null)
  const sessionLangRef = useRef<string>('hi')
  const handsFreeMicRef = useRef<boolean>(false)
  const autoSilenceEnabledRef = useRef<boolean>(true)
  const isSpeakingRef = useRef<boolean>(false)
  const isListeningRef = useRef<boolean>(false)
  const isTranscribingRef = useRef<boolean>(false)
  const sendTurnRef = useRef<(
    txt: string,
    conf?: number,
    obscured?: boolean,
    timing?: { endOfSpeechAt: number; audioSubmittedAt: number; transcriptReceivedAt: number },
    inputSource?: 'voice' | 'keypad' | 'text' | 'qa',
  ) => Promise<void>>(async () => {})
  const triggerSilenceRef = useRef<() => Promise<void>>(async () => {})
  const startListeningRef = useRef<(autoOpened?: boolean) => Promise<void>>(async () => {})

  sessionIdRef.current = sessionId
  sessionLangRef.current = session?.language || 'hi'
  handsFreeMicRef.current = handsFreeMic
  autoSilenceEnabledRef.current = autoSilenceEnabled
  isSpeakingRef.current = isSpeaking
  isListeningRef.current = isListening
  isTranscribingRef.current = isTranscribing

  const speechRecSupported = typeof window !== 'undefined' && (
    'SpeechRecognition' in window || 'webkitSpeechRecognition' in window
  )
  const ttsSupported = typeof window !== 'undefined' && 'speechSynthesis' in window

  const clearAutoListenTimer = useCallback(() => {
    if (autoListenTimerRef.current !== null) {
      window.clearTimeout(autoListenTimerRef.current)
      autoListenTimerRef.current = null
    }
  }, [])

  const stopVadMonitor = useCallback(() => {
    if (vadIntervalRef.current !== null) {
      window.clearInterval(vadIntervalRef.current)
      vadIntervalRef.current = null
    }
    if (audioCtxRef.current) {
      try { audioCtxRef.current.close() } catch {}
      audioCtxRef.current = null
    }
    setMicLevel(0)
    setVadSpeechDetected(false)
  }, [])

  const clearSilenceCountdown = useCallback(() => {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current)
      silenceTimerRef.current = null
    }
    if (silenceIntervalRef.current !== null) {
      window.clearInterval(silenceIntervalRef.current)
      silenceIntervalRef.current = null
    }
    setSilenceCountdownMs(null)
  }, [])

  const startSilenceCountdown = useCallback(() => {
    clearSilenceCountdown()
    if (!autoSilenceEnabledRef.current || !sessionIdRef.current) return
    const deadline = performance.now() + 5000
    setSilenceCountdownMs(5000)
    silenceIntervalRef.current = window.setInterval(() => {
      const rem = Math.max(0, deadline - performance.now())
      setSilenceCountdownMs(rem)
    }, 100)
    silenceTimerRef.current = window.setTimeout(() => {
      if (vadHasSpokenRef.current || isTranscribingRef.current || isSpeakingRef.current || !sessionIdRef.current) {
        clearSilenceCountdown()
        return
      }
      clearSilenceCountdown()
      triggerSilenceRef.current()
    }, 5000)
  }, [clearSilenceCountdown])

  const stopCaptureNow = useCallback(() => {
    clearAutoListenTimer()
    stopVadMonitor()
    captureGenRef.current += 1
    vadHasSpokenRef.current = false
    manualMicStopRef.current = false
    if (asrAbortRef.current) {
      asrAbortRef.current.abort()
      asrAbortRef.current = null
    }
    if (recognitionRef.current) {
      try { recognitionRef.current.stop() } catch {}
      recognitionRef.current = null
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      try { mediaRecorderRef.current.stop() } catch {}
    }
    mediaRecorderRef.current = null
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach(t => t.stop())
      mediaStreamRef.current = null
    }
    setIsListening(false)
    setIsTranscribing(false)
    setInterimText('')
  }, [clearAutoListenTimer, stopVadMonitor])

  const stopAllAudio = useCallback(() => {
    clearAutoListenTimer()
    speechGenRef.current += 1
    if (speakAbortRef.current) {
      speakAbortRef.current.abort()
      speakAbortRef.current = null
    }
    if (audioRef.current) {
      try { audioRef.current.pause(); audioRef.current.currentTime = 0 } catch {}
      audioRef.current = null
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current)
      audioUrlRef.current = null
    }
    if (ttsSupported) {
      window.speechSynthesis.cancel()
    }
  }, [clearAutoListenTimer, ttsSupported])

  const stopSpeechNow = useCallback(async () => {
    const t0 = performance.now()
    stopAllAudio()
    setIsSpeaking(false)
    const lat = Math.max(1, Math.round(performance.now() - t0))
    setInterruptLatency(lat)
    if (sessionIdRef.current) {
      api.sendInterrupt(sessionIdRef.current).catch(() => {})
    }
    return lat
  }, [stopAllAudio])

  const speakReply = useCallback((
    text: string,
    lang: string,
    callEnded: boolean,
    onFirstAudible?: () => void,
  ) => {
    clearSilenceCountdown()
    stopAllAudio()
    const myGen = ++speechGenRef.current
    let audibleRecorded = false
    const markAudible = () => {
      if (audibleRecorded || myGen !== speechGenRef.current) return
      audibleRecorded = true
      onFirstAudible?.()
    }

    const finishAgentSpeech = () => {
      if (myGen !== speechGenRef.current) return
      setIsSpeaking(false)
      if (callEnded || !sessionIdRef.current) return
      if (!handsFreeMicRef.current && autoSilenceEnabledRef.current) {
        startSilenceCountdown()
      }
      if (handsFreeMicRef.current) {
        clearAutoListenTimer()
        autoListenTimerRef.current = window.setTimeout(() => {
          autoListenTimerRef.current = null
          if (
            myGen === speechGenRef.current &&
            sessionIdRef.current &&
            handsFreeMicRef.current &&
            !isListeningRef.current &&
            !isTranscribingRef.current
          ) {
            startListeningRef.current(true)
          }
        }, AUTO_LISTEN_ECHO_GUARD_MS)
      }
    }

    if (!ttsEnabled) {
      markAudible()
      finishAgentSpeech()
      return
    }
    const spoken = cleanTextForSpeech(text, lang)
    if (!spoken) {
      markAudible()
      finishAgentSpeech()
      return
    }

    const playBrowserTts = () => {
      if (myGen !== speechGenRef.current) return
      if (!ttsSupported) {
        markAudible()
        finishAgentSpeech()
        return
      }
      const utt = new SpeechSynthesisUtterance(spoken)
      const bcp = bcp47ForLang(lang)
      utt.rate = speechRate
      utt.lang = bcp
      const voices = window.speechSynthesis.getVoices()
      const match = voices.find(v => v.lang.toLowerCase().startsWith(bcp.slice(0, 2).toLowerCase()))
        || voices.find(v => v.lang.toLowerCase().includes('in'))
      if (match) utt.voice = match

      utt.onstart = () => {
        if (myGen === speechGenRef.current) {
          setIsSpeaking(true)
          markAudible()
        }
      }
      utt.onend = () => {
        finishAgentSpeech()
      }
      utt.onerror = () => {
        finishAgentSpeech()
      }
      setIsSpeaking(true)
      window.speechSynthesis.speak(utt)
    }

    if (cloudVoiceEnabled) {
      const controller = new AbortController()
      speakAbortRef.current = controller
      setIsSpeaking(true)
      api.speakText(spoken, lang, controller.signal)
        .then(blob => {
          if (myGen !== speechGenRef.current || controller.signal.aborted) {
            return
          }
          const url = URL.createObjectURL(blob)
          audioUrlRef.current = url
          const audio = new Audio(url)
          audio.playbackRate = speechRate
          audioRef.current = audio
          audio.onplaying = () => {
            if (myGen === speechGenRef.current) markAudible()
          }
          audio.onended = () => {
            if (audioUrlRef.current === url) {
              URL.revokeObjectURL(url)
              audioUrlRef.current = null
            }
            finishAgentSpeech()
          }
          audio.onerror = () => {
            if (audioUrlRef.current === url) {
              URL.revokeObjectURL(url)
              audioUrlRef.current = null
            }
            if (myGen !== speechGenRef.current) return
            setIsSpeaking(false)
            playBrowserTts()
          }
          audio.play().then(() => {
            if (myGen === speechGenRef.current) markAudible()
          }).catch(() => {
            if (myGen !== speechGenRef.current) return
            setIsSpeaking(false)
            playBrowserTts()
          })
        })
        .catch(() => {
          if (myGen !== speechGenRef.current || controller.signal.aborted) return
          setIsSpeaking(false)
          playBrowserTts()
        })
      return
    }

    playBrowserTts()
  }, [speechRate, ttsEnabled, ttsSupported, status, cloudVoiceEnabled, clearSilenceCountdown, clearAutoListenTimer, startSilenceCountdown, stopAllAudio])

  const activePersonaPhone = selectedPersona.isNew ? customPhone : selectedPersona.phone
  const refreshDashboard = useCallback(() => {
    api.getDashboard(undefined, sessionTokenRef.current).then(setDashboard).catch(err => {
      if (err?.status === 403 && activePersonaPhone && sessionTokenRef.current) {
        api.getDashboard(activePersonaPhone, sessionTokenRef.current).then(setDashboard).catch(() => {})
      }
    })
  }, [activePersonaPhone])

  useEffect(() => {
    api.getStatus().then(setStatus).catch(() => {})
    refreshDashboard()
    const id = setInterval(refreshDashboard, 2500)
    return () => {
      clearInterval(id)
      clearSilenceCountdown()
      stopCaptureNow()
      stopAllAudio()
    }
  }, [refreshDashboard, clearSilenceCountdown, stopCaptureNow, stopAllAudio])

  useEffect(() => {
    if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight
  }, [messages])

  useEffect(() => {
    if (!callActive) return
    setCallElapsedSec(0)
    const id = window.setInterval(() => setCallElapsedSec(t => t + 1), 1000)
    return () => window.clearInterval(id)
  }, [callActive, sessionId])

  const addMsg = (role: 'agent' | 'caller', text: string) => {
    setMessages(m => [...m, { role, text }])
  }

  const startCallWithMode = async (forceVoiceFirst?: boolean) => {
    clearSilenceCountdown()
    stopCaptureNow()
    stopAllAudio()
    setIsSpeaking(false)
    setMessages([])
    setSilenceCount(0)
    setInterruptLatency(null)
    setReplyLatency(null)
    setLastGuardrail(null)
    setCallElapsedSec(0)
    setVoiceError(null)
    setAsrFallbackOffer(false)
    if (typeof forceVoiceFirst === 'boolean') {
      setHandsFreeMic(forceVoiceFirst)
      handsFreeMicRef.current = forceVoiceFirst
    }
    const phoneToCall = selectedPersona.isNew ? customPhone : selectedPersona.phone
    const r = await api.startCall(phoneToCall)
    sessionIdRef.current = r.session_id
    if (r.session_token) sessionTokenRef.current = r.session_token
    setSessionId(r.session_id)
    setSession(r.session)
    setCallActive(true)
    addMsg('agent', r.reply)
    speakReply(r.reply, r.session.language, false)
    setTimeout(() => inputRef.current?.focus(), 100)
  }

  const startCall = () => startCallWithMode(false)
  const startVoiceCall = () => startCallWithMode(true)

  const endCall = useCallback((preserveGoodbyeAudio = false) => {
    clearSilenceCountdown()
    clearAutoListenTimer()
    stopCaptureNow()
    if (!preserveGoodbyeAudio) {
      stopAllAudio()
      setIsSpeaking(false)
    }
    sessionIdRef.current = null
    setCallActive(false)
    setSessionId(null)
    setSession(null)
  }, [clearSilenceCountdown, clearAutoListenTimer, stopCaptureNow, stopAllAudio])

  const sendTurnText = useCallback(async (
    rawText: string,
    overrideConf?: number,
    overrideObscured?: boolean,
    timing?: { endOfSpeechAt: number; audioSubmittedAt: number; transcriptReceivedAt: number },
    inputSource?: 'voice' | 'keypad' | 'text' | 'qa',
  ) => {
    const sid = sessionIdRef.current
    if (!sid || !rawText.trim()) return
    clearSilenceCountdown()
    clearAutoListenTimer()
    if (isListeningRef.current) {
      stopCaptureNow()
    }
    if (isSpeaking) {
      await stopSpeechNow()
    }
    const text = rawText.trim()
    const isDigitalKeypad = inputSource === 'keypad'
    const conf = isDigitalKeypad ? 1.0 : (overrideConf ?? confidence)
    const obscured = isDigitalKeypad ? false : (overrideObscured ?? isObscured)
    const resolvedSource = inputSource ?? ((conf < 0.7 || obscured) ? 'qa' : 'text')
    addMsg('caller', `${text}${obscured ? ' [obscured]' : ''}${conf < 0.7 ? ` [conf:${conf.toFixed(2)}]` : ''}`)
    const turnReqAt = performance.now()
    const endOfSpeechAt = timing?.endOfSpeechAt ?? turnReqAt
    const audioSubmittedAt = timing?.audioSubmittedAt ?? endOfSpeechAt
    const transcriptReceivedAt = timing?.transcriptReceivedAt ?? turnReqAt
    const r = await api.sendTurn(sid, text, conf, obscured, resolvedSource)
    if (sessionIdRef.current !== sid) return
    const turnRespAt = performance.now()
    setSession(r.session)
    setSilenceCount(r.session.silence_timeout_count ?? 0)
    if (r.guardrail) setLastGuardrail(r.guardrail)
    else if (r.receipt) setLastGuardrail(null)
    addMsg('agent', r.reply)
    speakReply(r.reply, r.session.language, r.call_ended, () => {
      const firstAudibleAt = performance.now()
      setReplyLatency({
        vadTailMs: Math.max(0, Math.round(audioSubmittedAt - endOfSpeechAt)),
        asrMs: Math.max(0, Math.round(transcriptReceivedAt - audioSubmittedAt)),
        dialogueMs: Math.max(0, Math.round(turnRespAt - turnReqAt)),
        ttsPlayMs: Math.max(0, Math.round(firstAudibleAt - turnRespAt)),
        firstAudibleMs: Math.max(0, Math.round(firstAudibleAt - endOfSpeechAt)),
      })
    })
    if (r.receipt) refreshDashboard()
    if (r.call_ended) {
      endCall(true)
      refreshDashboard()
    }
  }, [confidence, isObscured, isSpeaking, clearSilenceCountdown, clearAutoListenTimer, stopCaptureNow, stopSpeechNow, speakReply, refreshDashboard, endCall])

  sendTurnRef.current = sendTurnText

  const sendTurn = async () => {
    const text = inputText.trim()
    if (!text) return
    setInputText('')
    await sendTurnText(text)
  }

  const sendSilence = useCallback(async () => {
    const sid = sessionIdRef.current
    if (!sid) return
    clearSilenceCountdown()
    stopCaptureNow()
    const r = await api.sendSilence(sid)
    if (sessionIdRef.current !== sid) return
    setSilenceCount(r.session.silence_timeout_count ?? 0)
    addMsg('agent', `[5s SILENCE] ${r.reply}`)
    setSession(r.session)
    speakReply(r.reply, r.session.language, r.call_ended)
    if (r.call_ended) {
      endCall(true)
      refreshDashboard()
    }
  }, [clearSilenceCountdown, stopCaptureNow, speakReply, endCall, refreshDashboard])

  triggerSilenceRef.current = sendSilence

  const sendDrop = async () => {
    if (!sessionId) return
    clearSilenceCountdown()
    stopCaptureNow()
    await api.sendDrop(sessionId)
    addMsg('agent', '[CALL DROPPED — state saved 30 min]')
    endCall(false)
    refreshDashboard()
  }

  const sendInterrupt = async () => {
    if (!sessionId) return
    const lat = await stopSpeechNow()
    addMsg('agent', `[INTERRUPT — local audio stopped in ${lat}ms]`)
  }

  // Real microphone voice capture (Web Speech API zero-key primary + Gemini MediaRecorder with VAD auto-stop)
  const startListening = useCallback(async (autoOpened = false) => {
    if (!sessionIdRef.current || isListeningRef.current || isTranscribingRef.current) return
    setVoiceError(null)
    setAsrFallbackOffer(false)
    clearAutoListenTimer()
    clearSilenceCountdown()

    // Barge-in immediately if agent is speaking when caller starts speaking/listening
    if (isSpeaking) {
      const lat = await stopSpeechNow()
      addMsg('agent', `[BARGE-IN — local audio stopped in ${lat}ms]`)
    }

    const myCaptureGen = ++captureGenRef.current
    const activeSid = sessionIdRef.current
    if (!activeSid) return

    const useGeminiMic = Boolean((status?.vertex_asr_selected || status?.gemini_configured) && cloudVoiceEnabled && cloudAsrEnabled)
    if (!useGeminiMic && speechRecSupported) {
      const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
      const rec = new SR()
      rec.lang = bcp47ForLang(sessionLangRef.current)
      rec.interimResults = true
      rec.continuous = false

      let srSpeechEndedAt = 0
      let srSubmittedTurn = false
      let srPermissionDenied = false
      const srStartedAt = performance.now()
      rec.onspeechstart = () => {
        srSpeechEndedAt = 0
        clearSilenceCountdown()
        setVadSpeechDetected(true)
        if (ttsSupported && window.speechSynthesis.speaking) {
          stopSpeechNow()
        }
      }
      rec.onspeechend = () => {
        srSpeechEndedAt = performance.now()
      }
      rec.onresult = (event: any) => {
        if (myCaptureGen !== captureGenRef.current || sessionIdRef.current !== activeSid) return
        let interim = ''
        let finalTx = ''
        let finalConf = 0.9
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const res = event.results[i]
          if (res.isFinal) {
            finalTx += res[0].transcript
            if (typeof res[0].confidence === 'number' && res[0].confidence > 0) {
              finalConf = res[0].confidence
            }
          } else {
            interim += res[0].transcript
          }
        }
        setInterimText(interim)
        if (finalTx.trim()) {
          srSubmittedTurn = true
          const transcriptAt = performance.now()
          const endAt = srSpeechEndedAt || transcriptAt
          setMicDiagnostics({
            durationMs: Math.round(transcriptAt - srStartedAt),
            audioSize: 0,
            speechDetected: true,
            asrProvider: 'browser_speech',
            asrStatus: '200',
            confidence: finalConf,
            obscured: false,
            failureReason: 'none',
          })
          setInterimText('')
          setIsListening(false)
          setVadSpeechDetected(false)
          sendTurnRef.current(finalTx.trim(), finalConf, undefined, {
            endOfSpeechAt: endAt,
            audioSubmittedAt: endAt,
            transcriptReceivedAt: transcriptAt,
          }, 'voice')
        }
      }
      rec.onerror = (ev: any) => {
        if (myCaptureGen !== captureGenRef.current) return
        setIsListening(false)
        setVadSpeechDetected(false)
        setInterimText('')
        setMicDiagnostics({
          durationMs: Math.round(performance.now() - srStartedAt),
          audioSize: 0,
          speechDetected: false,
          asrProvider: 'browser_speech',
          asrStatus: `err:${ev.error || 'unknown'}`,
          confidence: 0,
          obscured: true,
          failureReason: String(ev.error || 'browser_speech_error'),
        })
        if (ev.error === 'not-allowed' || ev.error === 'service-not-allowed' || ev.error === 'network') {
          srPermissionDenied = true
          setHandsFreeMic(false)
          handsFreeMicRef.current = false
        }
        setVoiceError(
          ev.error === 'network'
            ? 'Browser Speech API unavailable in this browser — type below or add GEMINI_API_KEY in .env for cloud mic.'
            : `Mic error: ${ev.error}. Switched to manual/text mode — type below.`
        )
      }
      rec.onend = () => {
        if (myCaptureGen === captureGenRef.current) {
          setIsListening(false)
          setVadSpeechDetected(false)
          if (!srSubmittedTurn && !srPermissionDenied && autoSilenceEnabledRef.current && sessionIdRef.current && !isSpeakingRef.current) {
            startSilenceCountdown()
          }
        }
      }
      recognitionRef.current = rec
      setIsListening(true)
      try {
        rec.start()
      } catch {
        srPermissionDenied = true
        setIsListening(false)
        setHandsFreeMic(false)
        handsFreeMicRef.current = false
        setVoiceError('Microphone permission denied or unavailable — switched to manual/text mode.')
        return
      }
      if (autoOpened && autoSilenceEnabledRef.current) {
        startSilenceCountdown()
      }
      return
    }

    if (!useGeminiMic) {
      setHandsFreeMic(false)
      handsFreeMicRef.current = false
      setVoiceError('Browser Speech Recognition is unsupported here — type below or add GEMINI_API_KEY in .env for cloud mic.')
      return
    }

    // Gemini MediaRecorder with automatic Web Audio VAD silence-stop
    if (!navigator.mediaDevices?.getUserMedia) {
      setHandsFreeMic(false)
      handsFreeMicRef.current = false
      setVoiceError('Microphone API unavailable in this browser context.')
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
      if (myCaptureGen !== captureGenRef.current || sessionIdRef.current !== activeSid) {
        stream.getTracks().forEach(t => t.stop())
        return
      }
      mediaStreamRef.current = stream
      vadHasSpokenRef.current = false
      vadSpeechFramesRef.current = 0
      vadStartAtRef.current = performance.now()
      manualMicStopRef.current = false

      const mr = new MediaRecorder(stream)
      const chunks: BlobPart[] = []
      mr.ondataavailable = e => { if (e.data.size > 0) chunks.push(e.data) }

      // Setup Web Audio AnalyserNode for automatic end-of-speech detection
      try {
        const AudioCtx = window.AudioContext || (window as any).webkitAudioContext
        if (AudioCtx) {
          const ctx = new AudioCtx()
          audioCtxRef.current = ctx
          const src = ctx.createMediaStreamSource(stream)
          const analyser = ctx.createAnalyser()
          analyser.fftSize = 1024
          src.connect(analyser)
          const timeData = new Uint8Array(analyser.fftSize)

          const startedAt = vadStartAtRef.current
          let noiseFloor = 0.012
          let lastSpeechAt = startedAt
          let consecutiveActive = 0
          lastSpeechAtRef.current = startedAt

          vadIntervalRef.current = window.setInterval(() => {
            if (myCaptureGen !== captureGenRef.current || mr.state !== 'recording') return
            analyser.getByteTimeDomainData(timeData)
            let sumSq = 0
            for (let i = 0; i < timeData.length; i++) {
              const v = (timeData[i] - 128) / 128
              sumSq += v * v
            }
            const rms = Math.sqrt(sumSq / timeData.length)
            setMicLevel(Math.min(1, rms * 10))

            const now = performance.now()
            const elapsed = now - startedAt
            if (elapsed < 250) {
              // Only calibrate ambient baseline on quiet samples so early caller speech isn't treated as noise.
              if (rms <= Math.max(0.025, noiseFloor * 2.5)) {
                noiseFloor = Math.min(0.035, Math.max(0.005, noiseFloor * 0.7 + rms * 0.3))
              }
            }

            const threshold = Math.max(0.012, noiseFloor * 2.2)
            if (rms >= threshold) {
              consecutiveActive += 1
              if (consecutiveActive >= VAD_MIN_SPEECH_FRAMES) {
                vadSpeechFramesRef.current += 1
                if (!vadHasSpokenRef.current) {
                  vadHasSpokenRef.current = true
                  setVadSpeechDetected(true)
                  clearSilenceCountdown()
                }
                lastSpeechAt = now
                lastSpeechAtRef.current = now
              }
            } else {
              consecutiveActive = 0
              if (!vadHasSpokenRef.current && elapsed >= 250) {
                noiseFloor = Math.min(0.035, Math.max(0.005, noiseFloor * 0.92 + rms * 0.08))
              }
            }

            if (vadHasSpokenRef.current && now - lastSpeechAt >= VAD_SILENCE_STOP_MS) {
              stopVadMonitor()
              if (mr.state === 'recording') mr.stop()
              return
            }

            if (!vadHasSpokenRef.current && elapsed >= VAD_NO_SPEECH_IDLE_MS) {
              stopVadMonitor()
              if (mr.state === 'recording') mr.stop()
              return
            }

            if (elapsed >= VAD_MAX_UTTERANCE_MS) {
              stopVadMonitor()
              if (mr.state === 'recording') mr.stop()
            }
          }, 50)
        }
      } catch {
        // If Web Audio analyser fails, manual Stop Mic still works cleanly
      }

      mr.onstop = async () => {
        stopVadMonitor()
        stream.getTracks().forEach(t => t.stop())
        if (mediaStreamRef.current === stream) mediaStreamRef.current = null
        setIsListening(false)
        if (myCaptureGen !== captureGenRef.current || sessionIdRef.current !== activeSid) return

        const durationMs = Math.max(0, Math.round(performance.now() - vadStartAtRef.current))
        const hadVadSpeech = vadHasSpokenRef.current
        const speechFrames = vadSpeechFramesRef.current
        const manualStop = manualMicStopRef.current
        const shouldTranscribe = hadVadSpeech || manualStop
        vadHasSpokenRef.current = false
        vadSpeechFramesRef.current = 0
        manualMicStopRef.current = false
        const expectedProvider = status?.vertex_asr_selected ? 'vertex_asr' : 'gemini_asr'
        const blob = new Blob(chunks, { type: mr.mimeType || 'audio/webm' })

        if (!shouldTranscribe || blob.size === 0 || (!manualStop && (speechFrames < 1 || blob.size < VAD_MIN_AUTO_BLOB_BYTES))) {
          setMicDiagnostics({
            durationMs,
            audioSize: blob.size,
            speechDetected: hadVadSpeech,
            asrProvider: expectedProvider,
            asrStatus: 'skipped_local',
            confidence: null,
            obscured: true,
            failureReason: blob.size === 0
              ? 'empty_audio_blob'
              : !shouldTranscribe
                ? 'no_speech_captured'
                : 'speech_too_short_or_noise_spike',
          })
          if (handsFreeMicRef.current && sessionIdRef.current === activeSid && !isSpeakingRef.current) {
            if (autoSilenceEnabledRef.current) startSilenceCountdown()
          } else if (autoSilenceEnabledRef.current && sessionIdRef.current === activeSid && !isSpeakingRef.current) {
            startSilenceCountdown()
          }
          return
        }

        clearSilenceCountdown()
        const audioSubmittedAt = performance.now()
        const endOfSpeechAt = hadVadSpeech && lastSpeechAtRef.current > 0
          ? Math.min(audioSubmittedAt, lastSpeechAtRef.current)
          : audioSubmittedAt

        const ctrl = new AbortController()
        asrAbortRef.current = ctrl
        setIsTranscribing(true)
        try {
          const res = await api.transcribeAudio(blob, sessionLangRef.current, ctrl.signal)
          if (myCaptureGen !== captureGenRef.current || sessionIdRef.current !== activeSid || ctrl.signal.aborted) return
          const transcriptReceivedAt = performance.now()
          const confVal = typeof res.confidence === 'number' ? res.confidence : null
          const obscuredVal = Boolean(res.is_obscured)
          setMicDiagnostics({
            durationMs,
            audioSize: blob.size,
            speechDetected: hadVadSpeech || manualStop,
            asrProvider: res.provider || expectedProvider,
            asrStatus: '200',
            confidence: confVal,
            obscured: obscuredVal,
            failureReason: obscuredVal || res.text === '...' ? 'asr_obscured_or_unintelligible' : 'none',
          })
          if (res.text) {
            await sendTurnRef.current(res.text, res.confidence, res.is_obscured, {
              endOfSpeechAt,
              audioSubmittedAt,
              transcriptReceivedAt,
            }, 'voice')
          } else if (handsFreeMicRef.current && sessionIdRef.current === activeSid) {
            startListeningRef.current(true)
          } else if (autoSilenceEnabledRef.current && sessionIdRef.current === activeSid) {
            startSilenceCountdown()
          }
        } catch (err: any) {
          if (myCaptureGen !== captureGenRef.current || ctrl.signal.aborted) return
          setMicDiagnostics({
            durationMs,
            audioSize: blob.size,
            speechDetected: hadVadSpeech || manualStop,
            asrProvider: expectedProvider,
            asrStatus: String(err?.status || 'network_error'),
            confidence: null,
            obscured: true,
            failureReason: err?.status ? `asr_http_${err.status}` : 'asr_network_or_parse_error',
          })
          setAsrFallbackOffer(speechRecSupported)
          setVoiceError(
            speechRecSupported
              ? 'Cloud speech recognition failed — speak again, type below, or switch to browser mic.'
              : 'Could not catch speech — speak again or type below.'
          )
          if (handsFreeMicRef.current && sessionIdRef.current === activeSid) {
            if (autoSilenceEnabledRef.current) startSilenceCountdown()
          }
        } finally {
          if (asrAbortRef.current === ctrl) asrAbortRef.current = null
          setIsTranscribing(false)
        }
      }

      mediaRecorderRef.current = mr
      setIsListening(true)
      mr.start(250)
      if (autoOpened && autoSilenceEnabledRef.current) {
        startSilenceCountdown()
      }
    } catch {
      stopVadMonitor()
      setHandsFreeMic(false)
      handsFreeMicRef.current = false
      setVoiceError('Microphone permission denied or unavailable — switched to manual/text mode.')
    }
  }, [status, cloudVoiceEnabled, cloudAsrEnabled, speechRecSupported, ttsSupported, isSpeaking, clearAutoListenTimer, clearSilenceCountdown, stopSpeechNow, stopVadMonitor, startSilenceCountdown])

  startListeningRef.current = startListening

  const toggleMic = async () => {
    if (!callActive) return
    setVoiceError(null)
    setAsrFallbackOffer(false)
    clearSilenceCountdown()

    if (isListening) {
      stopVadMonitor()
      manualMicStopRef.current = true
      if (recognitionRef.current) {
        try { recognitionRef.current.stop() } catch {}
      }
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        mediaRecorderRef.current.stop()
      }
      setIsListening(false)
      setInterimText('')
      return
    }

    await startListening()
  }

  const doReset = async () => {
    sessionTokenRef.current = null
    endCall(false)
    setMessages([])
    setLastGuardrail(null)
    setCallElapsedSec(0)
    await api.reset()
    refreshDashboard()
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    clearSilenceCountdown()
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendTurn() }
  }

  const smsByPhone = dashboard?.sms_by_caller || {}
  const receipts: any[] = dashboard?.receipts || []
  const drafts: any[] = dashboard?.ration_drafts || []
  const callbacks: any[] = dashboard?.callbacks || []

  const activeSmsPhones = Object.keys(smsByPhone)
  const displaySmsCallers = PERSONAS.filter(
    p => !p.isNew || selectedPersona.isNew || (smsByPhone[customPhone]?.messages?.length > 0)
  ).map(p => ({
    name: p.name,
    phone: p.isNew ? customPhone : p.phone,
    lang: p.lang,
    color: p.color,
  }))
  activeSmsPhones.forEach(ph => {
    if (!displaySmsCallers.some(c => c.phone === ph)) {
      displaySmsCallers.push({
        name: smsByPhone[ph].caller_name || 'Caller',
        phone: ph,
        lang: smsByPhone[ph].language?.toUpperCase() || 'SMS',
        color: C.green,
      })
    }
  })

  return (
    <div className="bolai-root" style={style.root}>
      {/* Voice & Key Status Banner */}
      <div style={style.banner(Boolean(status?.vertex_tts_selected || status?.vertex_asr_selected || status?.gemini_configured))}>
        <span
          aria-hidden="true"
          style={{
            width: 7, height: 7, borderRadius: '50%', display: 'inline-block',
            background: (status?.vertex_tts_selected || status?.vertex_asr_selected || status?.gemini_configured)
              ? C.green
              : (speechRecSupported && ttsSupported ? C.green : C.amber),
          }}
        />
        <span style={{ fontWeight: 600, color: C.text }}>
          {(status?.vertex_tts_selected || status?.vertex_asr_selected || status?.vertex_live_selected) && cloudVoiceEnabled
            ? `Vertex AI ${status?.handset_ready ? 'Voice' : 'Browser Voice'} (${status?.vertex_asr_selected && cloudAsrEnabled ? 'Vertex ASR' : 'Browser ASR'} + ${status?.vertex_tts_selected ? 'Native HI/TA TTS' : 'Neural TTS'})`
            : status?.handset_ready
            ? `Gemini Voice Active · Twilio PSTN (${cloudAsrEnabled && cloudVoiceEnabled ? 'Gemini ASR' : 'Browser ASR'})`
            : status?.gemini_configured && cloudVoiceEnabled
              ? `Gemini Cloud Voice Active (${cloudAsrEnabled ? 'Gemini ASR' : 'Browser ASR'} + Native HI/TA TTS)`
              : 'Keyless Voice Mode (Neural TTS · Browser Mic ASR · Zero API Keys)'}
        </span>
        <span style={{ color: C.muted }}>
          {status?.handset_ready
            ? (status?.vertex_live_selected ? 'Handset PSTN Ready (Vertex IAM ADC · Unverified)' : 'Handset PSTN Ready (Unverified)')
            : status?.twilio_configured
              ? 'Twilio creds set — handset bridge needs Vertex Live or GEMINI_API_KEY'
              : (status?.vertex_tts_selected || status?.vertex_asr_selected)
                ? 'GCP IAM ADC · Zero API Keys (Browser voice ready · Add Twilio creds for handset)'
                : status?.gemini_configured
                  ? 'Gemini Key Configured (SMS stays in simulator)'
                  : 'Browser Voice + Neural TTS active (Zero API Keys)'}
        </span>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' as const, color: C.muted }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
            <input type="checkbox" checked={cloudVoiceEnabled} onChange={e => setCloudVoiceEnabled(e.target.checked)} />
            {(status?.vertex_tts_selected || status?.vertex_asr_selected) ? 'Vertex AI Voice' : status?.gemini_configured ? 'Gemini Voice' : 'Neural TTS'}
          </label>
          {(status?.vertex_asr_selected || status?.gemini_configured) && cloudVoiceEnabled && speechRecSupported && (
            <label style={{ display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer' }} title="Toggle between Cloud ASR upload and browser Web Speech API">
              <input
                type="checkbox"
                checked={cloudAsrEnabled}
                onChange={e => {
                  setCloudAsrEnabled(e.target.checked)
                  setAsrFallbackOffer(false)
                  setVoiceError(null)
                }}
              />
              Cloud ASR
            </label>
          )}
          <label style={{ display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
            <input type="checkbox" checked={handsFreeMic} onChange={e => {
              setHandsFreeMic(e.target.checked)
              if (!e.target.checked) clearAutoListenTimer()
            }} />
            Hands-Free Mic
          </label>
          <label>Speech speed{' '}
            <select value={speechRate} onChange={e => setSpeechRate(Number(e.target.value))}>
              <option value={0.75}>Slower (0.75×)</option>
              <option value={0.85}>Slow (0.85×)</option>
              <option value={1}>Normal (1×)</option>
            </select>
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
            <input type="checkbox" checked={ttsEnabled} onChange={e => {
              setTtsEnabled(e.target.checked)
              if (!e.target.checked) stopAllAudio()
            }} />
            Voice TTS
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
            <input type="checkbox" checked={autoSilenceEnabled} onChange={e => {
              setAutoSilenceEnabled(e.target.checked)
              if (!e.target.checked) clearSilenceCountdown()
            }} />
            <span className="bolai-tabular">Auto 5s Silence</span>
          </label>
        </div>
      </div>

      {/* Header */}
      <div style={style.header}>
        <span style={{ fontSize: 17, fontWeight: 700, letterSpacing: '-0.02em', color: C.text }}>BolAI</span>
        <span style={{ color: C.muted, fontSize: 12 }}>
          Native-Language Voice Agent · Hindi · Hinglish · Tamil · Marathi
        </span>
        <span
          style={{ ...style.tag(C.muted), fontWeight: 500, fontSize: 10 }}
          title="Synthetic Indirapuram fixtures — zero live ride, food, SMS, or government portal APIs"
        >
          Synthetic Demo Fixtures
        </span>
        {isSpeaking && (
          <span style={{ ...style.tag(C.green), display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <span className="bolai-wave" aria-hidden="true"><span /><span /><span /><span /><span /></span>
            Speaking…
          </span>
        )}
        {isListening && (
          <span style={{ ...style.tag(vadSpeechDetected ? C.green : C.amber), display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <span className="bolai-wave" aria-hidden="true"><span /><span /><span /><span /><span /></span>
            {vadSpeechDetected ? 'Speech detected · auto-send on pause' : `Listening (${bcp47ForLang(session?.language || 'hi')})…`}
          </span>
        )}
        {isTranscribing && <span style={style.tag(C.amber)}>Transcribing…</span>}
        {silenceCountdownMs !== null && (
          <span className="bolai-tabular" style={style.tag(C.amber)}>
            Silence timeout in {(silenceCountdownMs / 1000).toFixed(1)}s
          </span>
        )}
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
          <button
            style={{
              ...style.btn(showQaTools ? '#18181B' : '#FFFFFF', showQaTools ? '#FFFFFF' : C.text),
              fontSize: 11,
              border: `1px solid ${showQaTools ? '#18181B' : '#D5CEC2'}`,
            }}
            onClick={() => setShowQaTools(v => !v)}
          >
            QA Simulator {showQaTools ? 'On' : 'Off'}
          </button>
          <button
            style={{
              ...style.btn(C.dangerSurface, C.dangerInk),
              border: `1px solid ${C.dangerBorder}`,
              fontSize: 11,
            }}
            onClick={doReset}
          >
            Reset Demo
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="bolai-body">
        {/* Left: Call Controls + Full-Height Conversation */}
        <div className="bolai-col bolai-col-left">
          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={{ ...style.panelTitle, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>Caller Persona</span>
              {!selectedPersona.isNew && (
                <span className="bolai-tabular" style={{ color: C.text, fontWeight: 500, fontSize: 11 }}>
                  {selectedPersona.phone}
                </span>
              )}
            </div>
            <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' as const }}>
              {PERSONAS.map(p => {
                const active = p.name === selectedPersona.name
                return (
                  <button
                    key={p.phone}
                    style={{
                      ...style.btn(active ? '#18181B' : '#FFFFFF', active ? '#FFFFFF' : C.text),
                      border: `1px solid ${active ? '#18181B' : '#DDD5C7'}`,
                      fontSize: 11,
                      padding: '4px 8px',
                    }}
                    onClick={() => setSelectedPersona(p)}
                  >
                    {p.name} <span style={{ opacity: 0.72, fontSize: 9.5 }}>{p.lang}</span>
                  </button>
                )
              })}
            </div>
            {selectedPersona.isNew && (
              <div style={{ marginTop: 6 }}>
                <input
                  style={{ ...style.input, fontSize: 12, padding: '4px 8px' }}
                  value={customPhone}
                  onChange={e => setCustomPhone(e.target.value)}
                  placeholder="Enter custom phone e.g. +919810099999"
                />
              </div>
            )}
          </div>

          <div style={{ ...style.panel, flexShrink: 0 }}>
            <div style={{ ...style.panelTitle, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap' as const, gap: 6 }}>
              <span>Call & Voice Controls</span>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                {silenceCount > 0 && <span className="bolai-tabular" style={style.tag(C.amber)}>Silence ×{silenceCount}</span>}
                {interruptLatency !== null && (
                  <span
                    data-testid="bargein-latency-pill"
                    className="bolai-tabular"
                    style={style.tag(C.slate)}
                    title="Local client playback-stop command latency (not response latency)"
                  >
                    Barge-in stop {interruptLatency}ms
                  </span>
                )}
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' as const }}>
              {!callActive ? (
                <>
                  <button
                    data-testid="start-voice-call-btn"
                    style={{
                      ...style.btn(C.green, '#FFFFFF'),
                      border: '1px solid #166534',
                      whiteSpace: 'nowrap' as const,
                    }}
                    onClick={startVoiceCall}
                  >
                    Start Voice Call
                  </button>
                  <button
                    style={{
                      ...style.btn('#FFFFFF', C.text),
                      border: '1px solid #D5CEC2',
                      whiteSpace: 'nowrap' as const,
                    }}
                    onClick={startCall}
                    title="Start or redial without auto-opening microphone"
                  >
                    Start / Redial
                  </button>
                </>
              ) : (
                <>
                  <button
                    style={{
                      ...style.btn(isListening ? '#92400E' : C.brand, '#FFFFFF'),
                      border: `1px solid ${isListening ? '#78350F' : '#9A3412'}`,
                    }}
                    onClick={toggleMic}
                  >
                    {isListening ? 'Tap to Finish' : 'Speak'}
                  </button>
                  <button
                    style={{
                      ...style.btn(C.dangerSurface, C.dangerInk),
                      border: `1px solid ${C.dangerBorder}`,
                    }}
                    onClick={sendDrop}
                  >
                    Drop Call
                  </button>
                  {showQaTools && (
                    <button
                      style={{
                        ...style.btn('#FFFFFF', C.text),
                        border: '1px solid #D5CEC2',
                      }}
                      onClick={sendSilence}
                    >
                      5s Silence
                    </button>
                  )}
                  <button
                    style={{ ...style.btn('#FFFFFF', C.text), border: '1px solid #D5CEC2' }}
                    onClick={sendInterrupt}
                  >
                    Interrupt
                  </button>
                  <div style={{ display: 'inline-flex', gap: 3, marginLeft: 'auto', alignItems: 'center' }} title="Keypad DTMF shortcut (intentional digital input)">
                    {['1', '2', '3'].map(d => (
                      <button key={d} className="bolai-dtmf" onClick={() => sendTurnText(d, 1.0, false, undefined, 'keypad')}>{d}</button>
                    ))}
                  </div>
                </>
              )}
            </div>

            {isListening && (
              <div style={{ marginTop: 6 }}>
                <div style={{ height: 5, borderRadius: 3, background: '#EFEAE0', overflow: 'hidden', border: '1px solid #D5CEC2' }}>
                  <div style={{
                    height: '100%',
                    width: `${Math.round(micLevel * 100)}%`,
                    background: vadSpeechDetected ? C.green : C.amber,
                    transition: 'width 60ms linear',
                  }} />
                </div>
                <div style={{ fontSize: 10, color: C.muted, marginTop: 3 }}>
                  {vadSpeechDetected
                    ? 'Speech heard — stops & sends automatically after ~1.1s pause'
                    : 'Speak naturally — auto-detects speech & pause'}
                </div>
              </div>
            )}

            {replyLatency && (
              <div
                data-testid="reply-latency-pill"
                className="bolai-tabular"
                style={{ marginTop: 5, fontSize: 10, color: C.muted, display: 'flex', gap: 8, flexWrap: 'wrap' as const }}
                title="Caller-experienced latency from end of speech to first audible agent playback"
              >
                <span>
                  <strong style={{ color: C.text }}>First audible reply:</strong> {replyLatency.firstAudibleMs}ms
                </span>
                <span>VAD pause {replyLatency.vadTailMs}ms</span>
                <span>ASR {replyLatency.asrMs}ms</span>
                <span>Turn {replyLatency.dialogueMs}ms</span>
                <span>TTS+Play {replyLatency.ttsPlayMs}ms</span>
              </div>
            )}

            {voiceError && (
              <div style={{ marginTop: 5, fontSize: 11, color: C.red, display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
                <span>{voiceError}</span>
                {asrFallbackOffer && speechRecSupported && (
                  <button
                    type="button"
                    onClick={() => {
                      setCloudAsrEnabled(false)
                      setAsrFallbackOffer(false)
                      setVoiceError(null)
                    }}
                    style={{
                      fontSize: 11, fontWeight: 600, padding: '2px 8px', borderRadius: 6,
                      border: `1px solid ${C.border}`, background: '#FFFFFF', color: C.text, cursor: 'pointer',
                    }}
                  >
                    Use browser mic
                  </button>
                )}
              </div>
            )}
            {interimText && (
              <div style={{ marginTop: 5, fontSize: 11, color: C.amber }}>
                Hearing: "{interimText}"
              </div>
            )}

            {callActive && showQaTools && (
              <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column' as const, gap: 4, paddingTop: 6, borderTop: `1px solid ${C.border}` }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' as const }}>
                  <label style={{ fontSize: 11, color: C.muted, display: 'flex', alignItems: 'center', gap: 6, flex: 1, minWidth: 165 }}>
                    <span className="bolai-tabular">Conf <strong style={{ color: confidence < 0.7 ? C.amber : C.green }}>{confidence.toFixed(2)}</strong></span>
                    <input type="range" min="0" max="1" step="0.05" value={confidence}
                      onChange={e => setConfidence(parseFloat(e.target.value))}
                      style={{ flex: 1 }} />
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 11, cursor: 'pointer' }}>
                    <input type="checkbox" checked={isObscured} onChange={e => setIsObscured(e.target.checked)} />
                    <span style={{ color: isObscured ? C.amber : C.muted }}>Obscured</span>
                  </label>
                </div>
                {micDiagnostics && (
                  <div
                    data-testid="mic-diagnostics"
                    className="bolai-tabular"
                    style={{ fontSize: 10, color: C.muted, display: 'flex', gap: 8, flexWrap: 'wrap' as const }}
                  >
                    <span>Mic: {micDiagnostics.durationMs}ms · {micDiagnostics.audioSize}B</span>
                    <span>Speech: {micDiagnostics.speechDetected ? 'yes' : 'no'}</span>
                    <span>ASR: {micDiagnostics.asrProvider} ({micDiagnostics.asrStatus})</span>
                    <span>Conf: {micDiagnostics.confidence === null ? 'n/a' : micDiagnostics.confidence.toFixed(2)}{micDiagnostics.obscured ? ' [obscured]' : ''}</span>
                    <span>Reason: {micDiagnostics.failureReason}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Chat transcript + Quick Sample Chips */}
          <div data-testid="chat-panel" style={{ ...style.panel, flex: 1, minHeight: 0, overflow: 'hidden' }}>
            <div style={style.panelTitle}>Conversation — {selectedPersona.name}</div>
            <div ref={chatRef} className="bolai-scroll bolai-chat-history" style={{ display: 'flex', flexDirection: 'column' as const, paddingRight: 4 }}>
              {messages.length === 0 && (
                <div style={{ color: C.muted, fontSize: 12, textAlign: 'center', marginTop: 20 }}>
                  Press "Start Voice Call" for hands-free voice, or "Start / Redial" to type or tap Speak
                </div>
              )}
              {messages.map((m, i) => (
                <div key={i} style={{ display: 'flex', flexDirection: 'column' as const, alignItems: m.role === 'agent' ? 'flex-start' : 'flex-end' }}>
                  <div style={{ fontSize: 10, color: C.muted, marginBottom: 2, paddingLeft: m.role === 'agent' ? 4 : 0, paddingRight: m.role !== 'agent' ? 4 : 0 }}>
                    {m.role === 'agent' ? 'BolAI' : selectedPersona.name}
                  </div>
                  <div style={style.bubble(m.role === 'agent')}>{m.text}</div>
                </div>
              ))}
            </div>

            {callActive && (
              <>
                {showQaTools && (
                  <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' as const, marginTop: 6, flexShrink: 0, maxHeight: 54, overflowY: 'auto' as const }}>
                    {selectedPersona.samples.map((s, idx) => (
                      <button
                        key={idx}
                        style={{ ...style.btn('#FFFFFF', C.text), border: '1px solid #DDD5C7', fontSize: 10, padding: '3px 7px' }}
                        onClick={() => sendTurnText(s)}
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                )}
                <div style={{ display: 'flex', gap: 6, marginTop: 6, flexShrink: 0 }}>
                  <input ref={inputRef} style={style.input} value={inputText}
                    onFocus={() => {
                      clearSilenceCountdown()
                      if (isListening) stopCaptureNow()
                    }}
                    onChange={e => {
                      setInputText(e.target.value)
                      clearSilenceCountdown()
                      if (isListening) stopCaptureNow()
                    }}
                    onKeyDown={handleKeyDown}
                    placeholder={`Speak or type as ${selectedPersona.name}…`} />
                  <button style={style.btn()} onClick={sendTurn}>Send</button>
                </div>
              </>
            )}
          </div>
        </div>

        {/* Right Workspace: Live Status + SMS Feed + Receipts/Drafts/Callbacks */}
        <div className="bolai-col">
          <div data-testid="live-status-panel" style={{ ...style.panel, flexShrink: 0 }}>
            <div style={{ ...style.panelTitle, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' as const }}>
              <span>Live Call Status & Safety Pipeline</span>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center', textTransform: 'none' as const, letterSpacing: 'normal' }}>
                {lastGuardrail && (
                  <span
                    data-testid="guardrail-pill"
                    title={lastGuardrail.detail}
                    style={style.tag(
                      lastGuardrail.kind === 'consent_blocked'
                        ? C.red
                        : lastGuardrail.kind === 'low_conf_retry'
                          ? C.amber
                          : lastGuardrail.kind === 'multi_slot_extracted'
                            ? C.green
                            : C.slate
                    )}
                  >
                    {lastGuardrail.label}: {lastGuardrail.detail}
                  </span>
                )}
                {callActive && (
                  <span className="bolai-tabular" style={{ ...style.tag(callElapsedSec > 75 ? C.amber : C.green), fontFamily: 'ui-monospace, monospace' }}>
                    {String(Math.floor(callElapsedSec / 60)).padStart(2, '0')}:{String(callElapsedSec % 60).padStart(2, '0')} / 90s SLA
                  </span>
                )}
              </div>
            </div>
            {session ? (
              <div style={{ display: 'flex', flexDirection: 'column' as const, gap: 5 }}>
                <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' as const, fontSize: 12, alignItems: 'center' }}>
                  <div><span style={{ color: C.muted }}>State: </span>{stateBadge(session.state)}</div>
                  <div><span style={{ color: C.muted }}>Lang: </span>{langBadge(session.language)}</div>
                  {showQaTools && <div><span style={{ color: C.muted }}>Step: </span><code style={{ background: C.input, padding: '2px 6px', borderRadius: 4, border: `1px solid ${C.border}` }}>{session.sub_step}</code></div>}
                  {session.pickup && <div><span style={{ color: C.muted }}>Pickup: </span><strong>{session.pickup}</strong></div>}
                  {session.destination && <div><span style={{ color: C.muted }}>Drop: </span><strong>{session.destination}</strong></div>}
                  {session.preferred_vehicle && !session.ride_type && <div><span style={{ color: C.muted }}>Pref: </span><strong>{session.preferred_vehicle}</strong></div>}
                  {session.max_budget != null && <div><span style={{ color: C.muted }}>Budget: </span><strong>≤₹{session.max_budget}</strong></div>}
                  {session.ride_priority && <div><span style={{ color: C.muted }}>Priority: </span><strong>{session.ride_priority}</strong></div>}
                  {session.ride_type && <div><span style={{ color: C.muted }}>Ride: </span><strong>{session.ride_provider} {session.ride_type}</strong></div>}
                  {session.restaurant && <div><span style={{ color: C.muted }}>Restaurant: </span><strong>{session.restaurant}</strong></div>}
                  {session.delivery_address && <div><span style={{ color: C.muted }}>Address: </span><strong>{session.delivery_address}</strong></div>}
                  {session.booking_committed && <div><span style={style.tag(C.green)}>✓ Booked</span></div>}
                  {session.food_ordered && <div><span style={style.tag(C.green)}>✓ Ordered</span></div>}
                  {session.paperwork_done && <div><span style={style.tag(C.green)}>✓ Draft Saved</span></div>}
                  {session.pack_committed && <div><span style={style.tag(C.green)}>✓ Confirmed</span></div>}
                  {session.silence_timeout_count > 0 && <div><span className="bolai-tabular" style={style.tag(C.amber)}>Silence ×{session.silence_timeout_count}</span></div>}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 4, fontSize: 10, color: C.muted }}>
                  {(() => {
                    const step = session.sub_step
                    const done = session.booking_committed || session.food_ordered || session.paperwork_done || session.pack_committed || session.state === 'completed'
                    const atConsent = step === 'confirm_booking' || step === 'confirm_order' || step === 'confirm_address' || step === 'confirm_pack' || step.startsWith('confirm_field_')
                    const inFlow = Boolean(session.active_flow)
                    const stageIdx = done ? 4 : atConsent ? 3 : inFlow ? 1 : 0
                    const stages = ['1. Greet', '2. Extract Slots', '3. Verified Read-Back', '4. Explicit Consent', '5. Receipt Issued']
                    return stages.map((lbl, idx) => (
                      <span key={lbl} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <span style={{
                          padding: '1px 6px',
                          borderRadius: 4,
                          border: `1px solid ${idx <= stageIdx ? (done ? '#A7F3D0' : '#18181B') : '#DDD5C7'}`,
                          background: idx <= stageIdx ? (done ? '#ECFDF5' : '#EFEAE0') : '#FFFFFF',
                          color: idx <= stageIdx ? (done ? '#065F46' : '#161618') : C.muted,
                          fontWeight: idx === stageIdx ? 600 : 500,
                        }}>
                          {idx < stageIdx || done ? '✓ ' : ''}{lbl}
                        </span>
                        {idx < stages.length - 1 && <span style={{ opacity: 0.4 }}>›</span>}
                      </span>
                    ))
                  })()}
                </div>
                <RideFares session={session} onSay={(words, src) => sendTurnText(words, 1.0, false, undefined, src ?? 'keypad')} />
              </div>
            ) : (
              <div style={{ color: C.muted, fontSize: 12 }}>No active call. Select a caller and click "Start / Redial" — or try speaking Hindi, Hinglish, Tamil, or Marathi directly.</div>
            )}
          </div>

          <div data-testid="sms-panel" style={{ ...style.panel, flex: '0.9 1 0', minHeight: 120, overflow: 'hidden' }}>
            <div style={style.panelTitle}>Caller SMS Receipt Feed (Demo · Caller Language & Exact Digits)</div>
            <div className="bolai-sms-grid">
              {displaySmsCallers.map(p => {
                const callerSms = smsByPhone[p.phone]
                return (
                  <div key={p.phone} style={{ minHeight: 0, display: 'flex', flexDirection: 'column' as const, background: C.subCard, borderRadius: 6, padding: 8, overflow: 'hidden', border: `1px solid ${C.border}` }}>
                    <div style={{ fontSize: 11, fontWeight: 600, color: C.text, marginBottom: 4, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4, flexWrap: 'wrap' as const }}>
                      <span>{p.name} ({p.lang})</span>
                      <span className="bolai-tabular" style={{ color: C.muted, fontSize: 10 }}>
                        {callerSms?.messages?.length ? <span style={style.tag(C.green)}>{callerSms.messages.length} SMS</span> : p.phone}
                      </span>
                    </div>
                    <div className="bolai-scroll">
                      {callerSms && callerSms.messages.length > 0 ? callerSms.messages.map((msg: any, i: number) => (
                        <div className="bolai-tabular" key={i} style={{ background: C.card, borderRadius: 6, padding: 7, marginBottom: 5, fontSize: 11, lineHeight: 1.45, whiteSpace: 'pre-wrap' as const, border: `1px solid ${C.border}` }}>
                          {msg.body}
                          <div className="bolai-tabular" style={{ color: C.muted, fontSize: 9, marginTop: 3 }}>
                            {new Date(msg.created_at * 1000).toLocaleTimeString()}
                          </div>
                        </div>
                      )) : <div style={{ color: C.muted, fontSize: 11, textAlign: 'center', marginTop: 24 }}>No messages yet</div>}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>

          {/* Bottom Row: Receipts, Ration Card Drafts, Callback Records side-by-side */}
          <div className="bolai-bottom-row">
            <div data-testid="receipts-panel" style={{ ...style.panel, minHeight: 0, overflow: 'hidden' }}>
              <div className="bolai-tabular" style={style.panelTitle}>Receipts ({receipts.length})</div>
              <div className="bolai-scroll">
                {receipts.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No receipts yet</div>}
                {receipts.map((r: any, i: number) => (
                  <div key={i} style={{ background: C.subCard, borderRadius: 6, padding: 7, marginBottom: 6, fontSize: 11, border: `1px solid ${C.border}` }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                      <span style={style.badge(C.green, '#065F46')}>
                        {r.flow_type}
                      </span>
                      <span style={{ color: C.muted, fontSize: 9.5 }}>{r.caller_name || r.caller_phone} · {r.language?.toUpperCase()}</span>
                    </div>
                    <div className="bolai-tabular" style={{ whiteSpace: 'pre-wrap' as const, color: C.text, lineHeight: 1.45 }}>{r.receipt_text}</div>
                  </div>
                ))}
              </div>
            </div>

            <div data-testid="drafts-panel" style={{ ...style.panel, minHeight: 0, overflow: 'hidden' }}>
              <div className="bolai-tabular" style={style.panelTitle}>Ration Card Drafts ({drafts.length})</div>
              <div className="bolai-scroll">
                {drafts.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No drafts saved</div>}
                {drafts.slice(0, 5).map((d: any, i: number) => (
                  <div key={i} className="bolai-tabular" style={{ fontSize: 11, background: C.subCard, borderRadius: 6, padding: 6, marginBottom: 6, border: `1px solid ${C.border}` }}>
                    <div style={{ fontWeight: 600, color: C.text }}>{d.full_name}</div>
                    <div style={{ color: C.muted }}>Ref: {d.reference} · {d.status}</div>
                    <div style={{ color: C.muted, fontSize: 10 }}>Card: {d.ration_card_number} · Helpline: {d.helpline}</div>
                  </div>
                ))}
              </div>
            </div>

            <div data-testid="callbacks-panel" style={{ ...style.panel, minHeight: 0, overflow: 'hidden' }}>
              <div className="bolai-tabular" style={style.panelTitle}>Callback Records ({callbacks.length})</div>
              <div className="bolai-scroll">
                {callbacks.length === 0 && <div style={{ color: C.muted, fontSize: 12 }}>No callbacks</div>}
                {callbacks.slice(0, 5).map((cb: any, i: number) => (
                  <div key={i} className="bolai-tabular" style={{ fontSize: 11, background: C.subCard, borderRadius: 6, padding: 6, marginBottom: 4, border: `1px solid ${C.border}` }}>
                    <div style={{ color: C.amber, fontWeight: 600 }}>{cb.caller_name || cb.caller_phone}</div>
                    <div style={{ color: C.muted }}>Step: {cb.pending_step} ({cb.reason})</div>
                    <div style={{ color: C.muted, fontSize: 9 }}>Expires: {new Date(cb.expires_at * 1000).toLocaleTimeString()}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
