# BolAI — Native-Language Voice Agent for Keypad-Phone Callers

**BolAI** helps callers without smartphones or internet complete real-world local tasks in **Hindi, Hinglish, and Tamil** over a voice-first workflow:

1. **Ride Booking** (`Auto` / `Car` in Indirapuram fixtures with landmark disambiguation & driver read-back)
2. **Food Ordering** (local restaurant menus, cart math, delivery-address check, & ETA read-back)
3. **Paperwork Assistance** (5-field Ration Card renewal draft verified field-by-field with digit-by-digit confirmation)

---

## Quick Start (Zero API Keys Required)

Start the entire app with a single command — **no `.env` file and no secret keys required**:

```bash
docker compose up --build
```

Open **[http://localhost:3000](http://localhost:3000)**.

- **Keyless Voice Mode** works out of the box:
  - Deterministic Python dialogue state machine, SQLite persistence, DTMF keypad, and SMS Simulator run locally.
  - Neural Indic TTS (`edge-tts` for Hindi/Tamil, with Web Speech `speechSynthesis` fallback) and browser Web Speech microphone ASR work without API keys.
- **Optional Cloud Voice Mode (`.env`):** Copy `.env.example` to `.env` and add `GEMINI_API_KEY` (for Gemini audio ASR + Gemini TTS / Live bridge) and/or Twilio credentials for inbound PSTN Media Streams (`/twilio/voice`, `/ws/twilio-stream`).

---

## Architecture: Why BolAI Doesn't Hallucinate

Standard LLM wrappers invent prices, skip consent, or double-book on repeated confirmations. BolAI separates **speech transport** from a **deterministic Python state machine** (`backend/dialogue/engine.py`):

- **≤15-word spoken replies** (`backend/dialogue/formatter.py`) with language-consistent spoken numbers (`format_tts_text`) and spaced-digit / character-by-character read-backs for plates, card numbers, and helplines.
- **Multi-slot natural NLU (`backend/dialogue/nlu.py`):** Extracts single-turn route + vehicle (`"Mandir se Railway Station auto book karo"`) or restaurant + quantity + item while still enforcing mandatory read-back consent.
- **Explicit read-back consent:** Negation markers, quoted/historical `"yes"` replies (`"Yes was my answer for pickup"`), low ASR confidence (`< 0.7`), or obscured speech never commit a booking, order, or ration-card draft.
- **Noisy-audio recovery:** Low confidence or obscured audio triggers a narrower landmark retry, then offers 2 numbered choices selectable by voice or DTMF keypad (`1` / `2` / `3`).
- **Mid-call language switch:** Switching to Tamil (`தமிழில் பேசுங்கள்`) preserves the caller's active flow and slots.
- **Drop-call resume (30 min TTL) & silence callbacks:** Mid-call drops persist in SQLite (`backend/db.py`); redialing summarizes progress and confirms before continuing. Two consecutive 5-second silences log a callback record.
- **Idempotency & live guardrail telemetry:** Duplicate confirmation (`Haan` twice) never creates duplicate receipts; the UI displays live pipeline state and guardrail triggers (`TurnResult.guardrail`).

---

## Keyless vs. Real Scope (Honest Prototype Boundaries)

| Capability | Default Keyless Docker Mode | With Optional `.env` Keys |
| :--- | :--- | :--- |
| Dialogue State, Slot Recovery, Idempotency | **Real** (Python + SQLite) | **Real** |
| Spoken Output (TTS) | **Real** (`edge-tts` neural HI/TA + browser fallback) | **Real** (Gemini TTS → `edge-tts` fallback) |
| Microphone Input (ASR) | **Real** (Browser Web Speech API + Web Audio VAD / text) | **Real** (Gemini multimodal audio ASR + VAD) |
| Ride Dispatch / Food Ordering / Ration Card | **Mocked** (Local Indirapuram fixtures + SQLite) | **Mocked** (Local fixtures + SQLite) |
| Outbound SMS & PSTN Call | **Simulated** (On-screen SMS Simulator) | **Wired** (`ENABLE_REAL_SMS=false` safe by default; Twilio TwiML + WS unit-tested with mocks, unverified on live handset) |

---

## Project Layout

```text
bolAI/
├── backend/
│   ├── main.py                  # FastAPI API, /api/voice/*, WebSocket & SPA serving
│   ├── config.py                # Key-safe .env loader & mode detection
│   ├── db.py                    # SQLite persistence (sessions, receipts, SMS, drafts, callbacks)
│   ├── session_manager.py       # Active sessions & 30-minute redial TTL
│   ├── dialogue/                # Pure-Python state machine, multi-slot NLU, templates, formatter
│   ├── runtime/                 # InterruptionController (<300ms) & SilenceTimer
│   └── voice/                   # Gemini Live/REST bridge & Twilio Media Stream handler
├── frontend/                    # React + Vite simulator, pipeline stepper, DTMF & dashboard
├── tests/                       # Pytest suite (65 tests), acceptance suite (106 assertions), Playwright E2E (35 checks)
├── fixtures.json                # Caller personas, landmarks, rides, restaurants, paperwork data
├── Dockerfile                   # Multi-stage Vite + FastAPI production image
└── docker-compose.yml           # Single-command startup on port 3000
```

---

## Verification

```bash
# Backend state-machine, consent, audio-hygiene & endpoint tests (65 passed)
python3 -m pytest -q

# Full SPEC acceptance scenarios (106 assertions across 5 calls)
python3 tests/test_acceptance_calls.py

# Browser E2E UI verification (with server running on :3000; 35/35 checks passed)
node tests/e2e_ui_test.mjs --headless --fast
```
