# BolAI — Project Architecture, Verification & Submission Brief

> **Purpose:** Technical reference and honest verification record for **BolAI**, a native-language voice agent for rides, food orders, and ration-card renewal in Hindi, Hinglish, and Tamil (`SPEC.md`).

---

## 1. Problem & Architecture

### Problem Statement
Voice interfaces for India's "Next Billion Users" frequently fail in real-world conditions due to:
1. **Hallucinated Entities & Pricing:** End-to-end generative LLM pipelines can invent landmarks, fares, or confirmation numbers.
2. **Noisy / Obscured Audio Loops:** Thick accents, traffic, and TV background noise drop ASR confidence and stall naive bots.
3. **Cognitive Overload:** Long spoken paragraphs and multi-question IVR trees overwhelm elderly and low-literacy callers.
4. **Poor Telephony Recovery:** Unbounded silence handling, slow barge-in cancellation, and lost state on mid-call network drops.

### Hybrid Voice + Deterministic State Architecture
BolAI separates **Speech I/O (ASR & TTS)** from **Dialogue State & Ground Truth**:
- **Telephony Entrypoint (`SPEC.md` §0):** [backend/voice/twilio_handler.py](backend/voice/twilio_handler.py) exposes `POST /twilio/voice` (TwiML `<Connect><Stream>`) and `/ws/twilio-stream` using pure-Python G.711 μ-law ↔ PCM16 encoding/decoding and 24 kHz→8 kHz downsampling (Python 3.11–3.14 compatible, zero `audioop` dependency), unique per-chunk playback mark tracking for multi-chunk barge-in (`clear`), post-playback 5-second `SilenceTimer`, bounded goodbye completion before close, and optional HMAC-SHA1 `X-Twilio-Signature` validation (`TWILIO_VALIDATE_SIGNATURE=true`). Real outbound SMS is disabled by default (`ENABLE_REAL_SMS=false`) so receipts go to the on-screen SMS simulator as required by [SPEC.md](SPEC.md).
- **Gemini Cloud Voice Layer (`GEMINI_API_KEY`) & Keyless `edge-tts` Fallback:** [backend/voice/gemini_live.py](backend/voice/gemini_live.py) implements `GeminiLiveBridge` (WebSocket `BidiGenerateContent` waiting for `setupComplete` before transmitting, single-utterance `inputTranscription` buffering, reply-scoped outbound audio gating, idle-flush recovery) alongside REST ASR (`transcribe_audio_detailed`) and TTS (`/api/voice/speak` via Gemini TTS with zero-key `edge-tts` neural Hindi/Tamil fallback).
- **Browser Mic, Pipeline Stepper, DTMF & Simulator UI:** [frontend/src/App.tsx](frontend/src/App.tsx) supports Gemini Cloud ASR/TTS when configured and Web Speech API (`SpeechRecognition` / `speechSynthesis`) + `edge-tts` in keyless environments, with generation-scoped audio/capture cancellation, automatic 5-second silence countdown timer, 5-stage call safety pipeline stepper, live guardrail telemetry pill, DTMF keypad (`1` / `2` / `3`), and `90s SLA` elapsed call timer.
- **Pure-Python Dialogue State Machine ([backend/dialogue/](backend/dialogue/engine.py)):** All fares, menus, landmarks, driver plates, confidence/negation gates, multi-slot extractions (`nlu.py`), `format_tts_text` language-consistent number normalization (`formatter.py`), and confirmation receipts resolve deterministically against [fixtures.json](fixtures.json) — never invented by an LLM.

---

## 2. Core Personas & Ground Truth Domain ([fixtures.json](fixtures.json))

Bounded demo domain in Indirapuram, Ghaziabad:
1. **Ramesh (`+919810000001`):** 58, Haryanvi Hindi + English words; needs explicit verbal read-back of driver name, spaced license plate, and fare.
2. **Lakshmi (`+919810000002`):** 67, slow Tamil; mixed Hindi–Tamil opener gets Hindi, explicit switch (`"தமிழில் பேசுங்கள்"`) moves subsequent turns to Tamil without corrupting active slots, and requires separate address and order confirmation turns.
3. **Vishal (`+919810000003`):** 34, visually impaired, fast Hinglish; triggers vague-pickup resolution (`"Ghar se"`), targeted slot correction (`"Metro nahi, Railway Station"`), and concise responses.

Domain fixtures:
- **Landmarks:** `Sai Baba Mandir` (`"mandir"`), `Sharma ji ki Dukaan` (`"kirana"`), `Rajiv Chowk Metro` (`"metro station"`), `Indira Nagar Gate`, `Railway Station` (`"station"`).
- **Rides & Driver:** Auto (₹80, 6 min), Car (₹210, 4 min); Driver Suresh (`HR26 TK 4371`).
- **Restaurants:** *Sharmaji Ka Dhaba* (thali ₹120, dal ₹60, two roti ₹40, 30 min), *Annapurna Mess* (dosa ₹60, idli ₹40, curd rice ₹50, 25 min), *Bhairo Chaat House* (samosa ₹15, pani puri ₹40, aloo tikki ₹30, 20 min).
- **Paperwork (Demo Ration-Card Renewal):** Synthetic citizen `Ram Kumar Sharma`, card `44556677`, `near Sai Baba Mandir`, mobile `9876543210`, mock ID `MOCK-ID-1234`, reference `RC-2024-1251`, demo helpline `1800000000`. Callers can confirm or edit any field on `"Nahi"`.

---

## 3. Implemented Conversational Guardrails ([SPEC.md](SPEC.md) §§2–4)

| Rule | Implementation |
| :--- | :--- |
| **Opening Register** | Opens in the caller's language (`"Namaste!"` for Hindi/Hinglish; `"வணக்கம்!"` for Tamil — separated in commit `710c197` so Tamil script does not appear inside Hindi/English chats, which is an intentional UX refinement over literal [SPEC.md](SPEC.md) §2 `"Namaste! வணக்கம்!"`). Greets known callers by name and asks new callers for theirs. Anonymous PSTN calls without `From` identity get unique session keys instead of mapping to Ramesh or sharing drop resume state. |
| **Language Switching** | Mixed HI+TA opener → Hindi; English inside Hindi → Hindi; `"தமிழில் பேசுங்கள்"` switches to Tamil; `"Hindi mein boliye"` switches back to Hindi. Pure switch requests re-prompt the active step without overwriting slots. |
| **Respectful Register & Length** | Hindi uses `"aap"` / `"ji"` (no `"tu"` / `"tum"`). Tamil uses polite honorifics and normalized Tamil phrasing. `clamp_spoken_sentences()`, `validate_sentences()`, and `format_tts_text()` enforce ≤ 15 words per sentence and consistent language-native spoken digits/amounts/ETAs. |
| **Explicit Commit Consent & Indic Scripts** | Negation markers, questions (`"haan?"`), and quoted/historical affirmations (`"Yes was my answer for pickup"`, `"do not book, yes"`, `"haan ka matlab kya hai"`, `"haan, வேண்டாம்"`) never commit. `confidence < 0.7` or `is_obscured=True` re-asks rather than booking/ordering/saving. Unicode NFC tokenization preserves Devanagari & Tamil combining marks. |
| **Multi-Slot Route & Food NLU** | Single-turn extraction (`extract_route_landmarks`, restaurant + item + qty in `engine.py`) populates slots cleanly while still jumping to explicit read-back confirmation rather than auto-booking (`guardrail.kind="multi_slot_extracted"`). |
| **Phonetic Read-Back** | Phone & ration card numbers read digit-by-digit (`"4 4 5 5 6 6 7 7"`); plates & references read character-by-character (`"H R 2 6, T K, 4 3 7 1"`, `"R C, 2 0 2 4, 1 2 5 1"`). |
| **Idempotent Booking & Task Lock** | `booking_committed` / `food_ordered` flags prevent double commits on repeated `"Haan"`. Mid-flow task switches prompt to finish or cancel the active task first. |
| **Confidence & Ambiguity Ladder** | Confidence `< 0.7` or obscured audio → narrower retry once → two numbered landmarks (`1. Sai Baba Mandir`, `2. Sharma ji ki Dukaan`). Numbered voice replies or DTMF keypad presses (`1`, `2`, `3`) resolve cleanly without looping. |
| **Targeted Correction** | `"Pickup Mandir nahi, Metro"` updates pickup cleanly without altering destination; `"Metro nahi, Railway Station"` updates destination; `"Auto nahi, Car"` updates ride type. |
| **5-Second Silence & Callback** | `SilenceTimer` (post-playback in Twilio WS / browser / WS sim) re-prompts once, writes one `callback_records` row (30m expiry) on second silence, and closes after goodbye playback completes or bounded fallback. |
| **Drop & 30-Min Resume** | Incomplete calls persist in SQLite `dropped_call_sessions` for 30 minutes; redial summarizes state, restores the exact saved sub-step (`add_items`, `confirm_address`, etc.), and separates resume consent from commit approval. |

---

## 4. End-to-End Architecture

```mermaid
flowchart TD
    Browser["React Voice & Sim UI (:3000)<br/>Gemini Voice or edge-tts/Web Speech + DTMF + Pipeline Stepper"]
    Phone["PSTN Keypad Phone (Twilio Media Streams)"]

    subgraph FastAPI ["FastAPI Container (:3000)"]
        SPA["Static Vite SPA (/assets, index.html)"]
        API["REST & WS API (/api/sim/*, /ws/sim/*, /api/voice/*)"]
        Twilio["Twilio Voice (/twilio/voice, /ws/twilio-stream)"]
    end

    subgraph Core ["Deterministic Dialogue Core (Pure Python)"]
        Engine["DialogueEngine & SessionManager"]
        NLU["nlu.py + language.py + formatter.py"]
        Fixtures["fixtures.json"]
        Hygiene["InterruptionController & SilenceTimer"]
    end

    subgraph VoiceLayer ["Gemini Voice & Neural TTS Layer"]
        Gemini["GeminiLiveBridge + REST ASR + Gemini TTS / edge-tts"]
    end

    DB[("SQLite (data/bolai.db)<br/>receipts, sms_messages, ration_card_drafts,<br/>callback_records, dropped_call_sessions")]

    Browser <-->|"/api/* & /ws/sim/*"| API
    Browser -->|"Static UI"| SPA
    Phone <-->|"mu-law 8kHz + marks"| Twilio
    Twilio <-->|"PCM16"| Gemini
    Gemini <-->|"Text turns"| Engine
    API <--> Engine
    Engine <--> NLU
    Engine <--> Fixtures
    Engine <--> Hygiene
    Engine <--> DB
```

---

## 5. Verification Status (Honest Test & Audit Scope)

1. **Automated Offline Backend Test Suite (`65 / 65` passed locally):**
   ```bash
   BOLAI_DB_PATH=/tmp/bolai-test.sqlite3 python3 -m pytest -v tests/
   ```
   - [tests/test_acceptance_calls.py](tests/test_acceptance_calls.py): **5 scenario tests** (`test_call_1` .. `test_call_5`, **106 assertions** via standalone runner) exercising the dialogue engine in text mode. Call 3 measures scripted text execution runtime rather than live PSTN audio, and Call 4 measures local `InterruptionController` callback invocation latency rather than audible media stoppage.
   - [tests/test_milestone_2.py](tests/test_milestone_2.py): **5 tests** for repeat/new caller detection, SQLite roundtrips, real expired-TTL drop exclusion, completed-call drop exclusion, and double-silence callback record creation.
   - [tests/test_milestone_3.py](tests/test_milestone_3.py): **16 tests** using test doubles & offline mocks for `InterruptionController` callback latency, `SilenceTimer` 50 ms scheduling check, G.711 μ-law ↔ PCM16 round-trip, 24 kHz→8 kHz downsampling, 8 kHz→16 kHz upsampling, key gating, mocked `/api/voice/speak` WAV synthesis & malformed REST ASR safety, mocked `GeminiLiveBridge` `setupComplete` handshake & post-`turnComplete` idle-flush buffering, mocked Twilio 2-chunk mark barge-in & goodbye close lifecycle, and `ENABLE_REAL_SMS=false` / HMAC-SHA1 signature / `ADMIN_API_TOKEN` checks.
   - [tests/test_rules.py](tests/test_rules.py): **39 tests** covering formatters, `format_tts_text` language-consistent spoken numbers, clean Tamil template checks, exhaustive template word/question validation, adversarial consent rejection matrices (quoted `"yes"`, negation, low confidence, obscured audio), Devanagari & Tamil end-to-end flows, multi-slot route & food NLU, guardrail telemetry, anonymous call isolation, exact SQLite food-resume sub-step preservation, pickup slot correction, and >15-word free-form address clamping.
2. **Playwright Browser E2E Suite (`35 / 35` checks passed against live `:3000` Docker container):**
   ```bash
   node tests/e2e_ui_test.mjs --headless --fast
   ```
   Verifies viewport layout without clipping, Ramesh Hindi ride flow, Lakshmi mixed-opener + mid-call Tamil switch food order, Vishal vague pickup + slot correction + drop + 2-turn redial resume, and Scenario 4 single-turn multi-slot route NLU + `"Yes was my answer for pickup"` adversarial consent block (`0` extra receipts).
3. **Frontend Build:** `npm --prefix frontend run build` compiles TypeScript + Vite bundle cleanly into `frontend/dist/`.
4. **Unverified Live Surface & Security Notes:**
   - **Live PSTN Handset & Acoustic SLA:** Live PSTN keypad-phone dialing through Twilio, end-to-end Gemini Live caller-audio loop on a real handset, true acoustic `<300ms` barge-in measurement, and 90-second live telephony completion remain **unverified** without Twilio credentials, a public `wss://` domain, and an Indian mobile call.
   - **Hardened Stream & Session Security:** `_verify_stream_token()` in [backend/voice/twilio_handler.py](backend/voice/twilio_handler.py#L209) now fails closed against a resolved WebSocket `stream_url` HMAC (no 64-hex fallback); `/api/dashboard` in [backend/main.py](backend/main.py#L130) enforces an HMAC `X-Session-Token` (issued on `/api/sim/start`) whenever `ADMIN_API_TOKEN` is set; and `SPEC_STRICT_GREETING=true` in [backend/config.py](backend/config.py#L51) provides a one-flag toggle if literal mixed-greeting checks are needed.

---

## 6. Clean Build, Operator Provisioning & Reproduction

### Local / Container Run
```bash
# 1. Configure environment (optional for local browser sim; required for Gemini / Twilio)
cp .env.example .env
# Edit .env with GEMINI_API_KEY, TWILIO_* creds, PUBLIC_BASE_URL=https://<your-domain>,
# TWILIO_VALIDATE_SIGNATURE=true, ADMIN_API_TOKEN=<secret>, ENABLE_REAL_SMS=false

# 2. Build & run with Docker Compose
docker compose up --build -d
# Open http://localhost:3000
```

### Reproducible Clean-Checkout Test (Keyless Python 3.11 Container)
```bash
audit_dir=$(mktemp -d)
git ls-files -z | tar -cf - --null -T - | tar -xf - -C "$audit_dir"
docker build -t bolai-audit "$audit_dir"
docker run --rm \
  --mount "type=bind,src=$audit_dir/tests,dst=/app/tests,readonly" \
  -e BOLAI_DB_PATH=/tmp/bolai-audit.sqlite3 \
  -e PYTHONDONTWRITEBYTECODE=1 bolai-audit \
  sh -c 'pip -q install pytest==8.3.5 && python -m pytest -q -p no:cacheprovider tests'
```
