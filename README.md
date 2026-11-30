# BolAI — Native-Language Voice Agent for Keypad-Phone Callers

**Live HTTPS Demo:** [https://bolai-556011687536.asia-south1.run.app](https://bolai-556011687536.asia-south1.run.app)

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

Open **[http://localhost:3000](http://localhost:3000)** (or test the live Cloud Run deployment at **[https://bolai-556011687536.asia-south1.run.app](https://bolai-556011687536.asia-south1.run.app)**).

- **Keyless Voice Mode** works out of the box:
  - Deterministic Python dialogue state machine, SQLite persistence, DTMF keypad, and SMS Simulator run locally.
  - Neural Indic TTS (`edge-tts` for Hindi/Tamil, with browser `speechSynthesis` fallback) and browser Web Speech microphone ASR work without API keys.
- **Optional Cloud Voice Mode (`.env`):** Copy `.env.example` to `.env` and add `GEMINI_API_KEY` (for Gemini audio ASR + Gemini TTS / Live bridge) and/or Twilio credentials for inbound PSTN Media Streams (`/twilio/voice`, `/ws/twilio-stream`).

---

## Environment Variables & API Keys

**Zero environment variables are required to run BolAI locally.** If omitted (no `.env`), every setting falls back safely to keyless browser voice/text mode and simulated SMS/dispatch. All 15 keys match [`.env.example`](.env.example):

| Variable | Required | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `PORT` | No | `3000` | HTTP server & Docker `HEALTHCHECK` port; dynamically overridden by cloud hosts (e.g., Cloud Run injects `PORT=8080`) |
| `BOLAI_DB_PATH` | No | `/app/data/bolai.db` (Docker) / `data/bolai.db` (local) | SQLite database file path for sessions, receipts, SMS simulator, drafts, and callbacks |
| `GEMINI_API_KEY` | No | `""` (empty) | Optional Google Gemini API key enabling multimodal audio ASR, Gemini TTS, and Gemini Live voice bridge |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Gemini REST model used for multimodal audio ASR transcription |
| `GEMINI_TTS_MODEL` | No | `gemini-2.5-flash-preview-tts` | Gemini TTS model used when `GEMINI_API_KEY` is configured (`edge-tts` fallback on error) |
| `GEMINI_LIVE_MODEL` | No | `models/gemini-2.5-flash-native-audio-preview-12-2025` | Gemini Live bidirectional WebSocket model bridged from Twilio Media Streams |
| `TWILIO_ACCOUNT_SID` | No | `""` (empty) | Optional Twilio Account SID for inbound PSTN call webhooks (`/twilio/voice`) and optional SMS |
| `TWILIO_AUTH_TOKEN` | No | `""` (empty) | Optional Twilio Auth Token for request signature verification, stream HMAC tokens, and REST calls |
| `TWILIO_PHONE_NUMBER` | No | `""` (empty) | Optional Twilio E.164 caller/sender number |
| `ENABLE_REAL_SMS` | No | `false` | Safety kill-switch: must be explicitly `true` (with Twilio creds) to send real carrier SMS; otherwise all SMS stay in the UI simulator |
| `TWILIO_VALIDATE_SIGNATURE` | No | `false` | Set `true` behind HTTPS with `PUBLIC_BASE_URL` to enforce Twilio `X-Twilio-Signature` HMAC validation |
| `PUBLIC_BASE_URL` | No | `""` (empty) | Public `https://` origin (e.g., tunnel/deployment URL) used to build signed `wss://.../ws/twilio-stream` URLs and verify webhooks |
| `ADMIN_API_TOKEN` | No | `""` (empty) | Optional shared bearer/header token (`X-Admin-Token`) gating `/api/dashboard` (full view) and `/api/reset` when exposed publicly |
| `SESSION_TOKEN_SECRET` | No | Derived from `ADMIN_API_TOKEN` or random ephemeral key | HMAC-SHA256 secret signing per-call `X-Session-Token` headers so callers can only read their own dashboard data when `ADMIN_API_TOKEN` is set |
| `SPEC_STRICT_GREETING` | No | `false` | Set `true` to prefix greetings with literal bilingual `"Namaste! வணக்கம்!"` instead of persona-specific opening text |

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
├── Dockerfile                   # Multi-stage Vite + FastAPI production image (honors PORT, default 3000)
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
