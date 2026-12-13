# BolAI — Native-Language Voice Agent for Keypad-Phone Callers

**Live HTTPS Demo:** [https://bolai-556011687536.asia-south1.run.app](https://bolai-556011687536.asia-south1.run.app) · **Walkthrough Video (2m 55s):** [https://www.youtube.com/watch?v=5htIn2tNSKI](https://www.youtube.com/watch?v=5htIn2tNSKI) · **Pitch Deck (10 slides):** [`BolAI_Idea_Deck.pdf`](BolAI_Idea_Deck.pdf)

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
- **Enterprise Vertex AI Mode (Zero API Keys via IAM ADC):** Set `VERTEX_TTS_PROJECT` (and optionally `VERTEX_ASR_PROJECT` / `VERTEX_LIVE_PROJECT`) to your GCP project ID so browser multimodal ASR (`/api/voice/transcribe`), native HI/TA TTS (`/api/voice/speak`), AND the Twilio PSTN Live bridge (`/ws/twilio-stream` via `gemini-3.8-live`) all run on Vertex AI using Application Default Credentials — no `GEMINI_API_KEY` required.
- **Optional Cloud Voice Mode (`.env`):** Copy `.env.example` to `.env` and add `GEMINI_API_KEY` (for AI Studio ASR/TTS or Live bridge) and/or Twilio credentials for inbound PSTN Media Streams (`/twilio/voice`, `/ws/twilio-stream`).

---

### Compare simulated ride fares

Choose **Vishal** and start a call. Say “Ride chahiye” → “Mandir” → “Railway Station”.
The original two choices are still Auto (₹80) and Car (₹210). Say **“Compare fares”**
or click the button in Live Call Status to hear three simulated provider quotes instead.

- Ask “Kaunsa sasta hai?” (Savera Auto, ₹80, 6 min), “Jaldi kaunsa aayega?”
  (Raahi Auto, ₹95, 3 min), or “Kitna difference hai?” (₹15 more for a pickup 3 minutes sooner).
- Ask “₹100 ke andar?” to hear both autos. Option 3 is Safar Car (₹210, 4 min).
- Say “Option two” for the full read-back. “Haan, ruko” leaves it pending;
  only a separate “Haan, book kar do” creates the simulated booking and receipt.

The providers are fictional. `demo_ride_quotes` in `fixtures.json` supplies flat prices and pickup times,
not live fare estimates, MCP calls or dispatch to any ride platform.

## Environment Variables & API Keys

**Zero environment variables are required to run BolAI locally.** If omitted (no `.env`), every setting falls back safely to keyless browser voice/text mode and simulated SMS/dispatch. See [`.env.example`](.env.example):

| Variable | Required | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `PORT` | No | `3000` | HTTP server & Docker `HEALTHCHECK` port; dynamically overridden by cloud hosts (e.g., Cloud Run injects `PORT=8080`) |
| `BOLAI_DB_PATH` | No | `/app/data/bolai.db` (Docker) / `data/bolai.db` (local) | SQLite database file path for sessions, receipts, SMS simulator, drafts, and callbacks |
| `VERTEX_TTS_PROJECT` | No | empty | Google Cloud **project ID** enabling Vertex AI TTS (and Vertex AI ASR when `VERTEX_ASR_PROJECT` is unset) via IAM ADC |
| `VERTEX_TTS_LOCATION` | No | `global` | Vertex AI TTS endpoint location (`global` recommended for `gemini-3.8-flash-tts`) |
| `VERTEX_TTS_MODEL` | No | `gemini-3.8-flash-tts` | Vertex native audio generation model ID |
| `VERTEX_ASR_PROJECT` | No | empty (`VERTEX_TTS_PROJECT`) | Optional override GCP project ID for Vertex AI multimodal audio ASR |
| `VERTEX_ASR_LOCATION` | No | `global` (`VERTEX_TTS_LOCATION`) | Vertex AI ASR endpoint location |
| `VERTEX_ASR_MODEL` | No | `gemini-3.5-flash-lite` | Vertex AI multimodal audio transcription model ID |
| `VERTEX_LIVE_PROJECT` | No | empty (`VERTEX_TTS_PROJECT`) | Optional override GCP project ID for Vertex AI Live bidirectional Twilio bridge |
| `VERTEX_LIVE_LOCATION` | No | `asia-south1` | Regional Vertex AI Live endpoint (`gemini-3.8-live` requires regional endpoint, not `global`) |
| `VERTEX_LIVE_MODEL` | No | `gemini-3.8-live` | Vertex AI Multimodal Live model ID bridged from Twilio Media Streams |
| `GEMINI_API_KEY` | No | `""` (empty) | Optional Google Gemini API key enabling AI Studio ASR/TTS and Gemini Live voice bridge |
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
| `SPEC_STRICT_GREETING` | No | `true` | Prefixes greetings with literal bilingual `"Namaste! வணக்கம்!"` (`false` switches to monolingual greeting per caller language) |

---

## Enable Vertex AI speech (ASR & TTS) on Cloud Run

1. In the billing-enabled project, enable `aiplatform.googleapis.com`. Confirm `gemini-3.8-flash-tts` and `gemini-3.5-flash-lite` are available in `global` (and `gemini-3.8-live` in `asia-south1` if using Twilio PSTN) and set a budget alert for demo usage.
2. Grant the **Cloud Run runtime service account** `roles/aiplatform.user` in that project. Authentication uses Application Default Credentials; do not download a service account key or add a `GEMINI_API_KEY`.
3. Deploy with `VERTEX_TTS_PROJECT=<project-id>` (covering browser TTS/ASR and Twilio Live `gemini-3.8-live` in `asia-south1` automatically). For local non-container testing, install `backend/requirements.txt` and run `gcloud auth application-default login` first.
4. Confirm `/api/status` reports `vertex_tts_selected: true` and `vertex_asr_selected: true`, then test synthesis & transcription directly:

```bash
curl --fail-with-body -sS "$SERVICE_URL/api/voice/speak" \
  -H 'Content-Type: application/json' \
  -d '{"text":"नमस्ते! आपको कहाँ जाना है?","language":"hi"}' -o greeting.wav

curl --fail-with-body -sS -F "audio=@greeting.wav" -F "language=hi" \
  "$SERVICE_URL/api/voice/transcribe"
```

With Vertex selected, server synthesis errors return HTTP 502 and the UI falls back to browser `speechSynthesis` rather than forwarding text to Edge TTS. Server transcription errors also return HTTP 502 without silently resubmitting your recorded audio to another provider — the UI offers an explicit **Use browser mic** button (and a **Cloud ASR** toggle) to switch subsequent turns to browser Web Speech recognition. Note that `/api/status` reports `browser_voice_ready` separately from `handset_ready` (`handset_ready` becomes `true` once Twilio credentials are configured alongside either Vertex AI IAM ADC or `GEMINI_API_KEY`). Unset `VERTEX_TTS_PROJECT` (and `VERTEX_ASR_PROJECT`) to restore the default keyless mode.

---

## Architecture: Why BolAI Doesn't Hallucinate

Standard LLM wrappers invent prices, skip consent, or double-book on repeated confirmations. BolAI separates **speech transport** from a **deterministic Python state machine** (`backend/dialogue/engine.py`):

- **≤15-word spoken replies** (`backend/dialogue/formatter.py`) with language-consistent spoken numbers (`format_tts_text`) and spaced-digit / character-by-character read-backs for plates, card numbers, and helplines.
- **Multi-slot natural NLU (`backend/dialogue/nlu.py`):** Extracts single-turn route + vehicle (`"Mandir se Railway Station auto book karo"`) or restaurant + quantity + item while still enforcing mandatory read-back consent.
- **Explicit read-back consent:** Negation markers, quoted/historical `"yes"` replies (`"Yes was my answer for pickup"`), low ASR confidence (`< 0.7`), or obscured speech never commit a booking, order, or ration-card draft.
- **Noisy-audio recovery & DTMF:** Low confidence or obscured audio triggers a narrower landmark retry, then offers 2 numbered choices selectable by voice, browser DTMF, or Twilio Media Stream `dtmf` events (`1` / `2` / `3`).
- **Mid-call language switch:** Switching to Tamil (`தமிழில் பேசுங்கள்`) preserves the caller's active flow and slots.
- **Drop-call resume (30 min TTL) & silence callbacks:** Mid-call drops persist in SQLite (`backend/db.py`); redialing summarizes progress and confirms before continuing. Two consecutive 5-second silences log a callback record.
- **Idempotency & live guardrail telemetry:** Duplicate confirmation (`Haan` twice) never creates duplicate receipts; the UI displays live pipeline state and guardrail triggers (`TurnResult.guardrail`).

---

## Keyless vs. Real Scope (Honest Prototype Boundaries)

| Capability | Default Keyless Docker Mode | Vertex AI Cloud Run Mode (Zero API Keys) | With Twilio `.env` Keys |
| :--- | :--- | :--- | :--- |
| Dialogue State, Slot Recovery, Idempotency | **Real** (Python + SQLite) | **Real** (Python + SQLite) | **Real** |
| Spoken Output (TTS) | **Real** (`edge-tts` neural HI/TA + browser fallback) | **Real** (Vertex AI `gemini-3.8-flash-tts` via ADC) | **Real** |
| Microphone Input (ASR) | **Real** (Browser Web Speech API + VAD / text) | **Real** (Vertex AI `gemini-3.5-flash-lite` multimodal ASR via ADC) | **Real** |
| Ride Dispatch / Food Ordering / Ration Card | **Mocked** (Local Indirapuram fixtures + SQLite) | **Mocked** (Local fixtures + SQLite) | **Mocked** |
| Outbound SMS & PSTN Call | **Simulated** (On-screen SMS Simulator) | **Simulated** (On-screen SMS Simulator) | **Wired** (`ENABLE_REAL_SMS=false` safe by default; Twilio TwiML + WS `media`/`dtmf` unit-tested with mocks) |

---

## Project Layout

```text
bolAI/
├── backend/
│   ├── main.py                  # FastAPI API, /api/voice/*, WebSocket & SPA serving
│   ├── config.py                # Key-safe .env & Vertex AI ADC config loader
│   ├── db.py                    # SQLite persistence (sessions, receipts, SMS, drafts, callbacks)
│   ├── session_manager.py       # Active sessions & 30-minute redial TTL
│   ├── dialogue/                # Pure-Python state machine, multi-slot NLU, templates, formatter
│   ├── runtime/                 # InterruptionController (<300ms) & SilenceTimer
│   └── voice/                   # Vertex AI / Gemini voice adapters & Twilio Media Stream handler
├── frontend/                    # React + Vite simulator, pipeline stepper, DTMF & dashboard
├── tests/                       # Pytest suite (70+ tests), acceptance suite (106 assertions), Playwright E2E (35 checks)
├── fixtures.json                # Caller personas, landmarks, rides, restaurants, paperwork data
├── Dockerfile                   # Multi-stage Vite + FastAPI production image (honors PORT, default 3000)
└── docker-compose.yml           # Single-command startup on port 3000
```

---

## Verification

```bash
# Backend state-machine, consent, Vertex AI ADC, DTMF & endpoint tests
python3 -m pytest -q

# Full SPEC acceptance scenarios (106 assertions across 5 calls)
python3 tests/test_acceptance_calls.py

# Browser E2E UI verification (with server running on :3000; 35/35 checks passed)
node tests/e2e_ui_test.mjs --headless --fast
```
