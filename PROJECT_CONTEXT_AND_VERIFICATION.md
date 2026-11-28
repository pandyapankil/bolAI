# BolAI — Project Architecture, Verification & Competition Readiness

> **Purpose:** Technical reference and honest verification record for **BolAI**, a native-language voice agent built for Hindi, Hinglish, and Tamil callers across ride booking, food ordering, and ration-card renewal workflows.

---

## 1. Problem & Architecture

### Problem Statement
Voice interfaces for India's "Next Billion Users" frequently fail in real-world conditions due to:
1. **Hallucinated Entities & Pricing:** End-to-end generative LLM pipelines can invent landmarks, fares, or confirmation numbers.
2. **Noisy / Obscured Audio Loops:** Thick accents, traffic, and TV background noise drop ASR confidence and stall naive bots.
3. **Cognitive Overload:** Long spoken paragraphs and multi-question IVR trees overwhelm elderly and low-literacy callers.
4. **Poor Telephony Recovery:** Missing barge-in cutoff, unhandled 5-second silences, and lost state on mid-call network drops.

### Hybrid Voice + Deterministic State Architecture
BolAI separates **Speech I/O (ASR & TTS)** from **Dialogue State & Ground Truth**:
- **Browser Voice Out of the Box (Zero Keys Required):** [`frontend/src/App.tsx`](file:///home/user/personal/bolAI/frontend/src/App.tsx) integrates browser Web Speech ASR (`SpeechRecognition` / `webkitSpeechRecognition`) and TTS (`window.speechSynthesis`) tuned to `hi-IN`, `ta-IN`, and `en-IN`, with real `speechSynthesis.cancel()` barge-in, character-by-character spoken codes, and an automatic 5-second silence countdown timer after TTS completes.
- **Optional Cloud Voice & PSTN (`GEMINI_API_KEY` + Twilio):**
  - [`backend/voice/gemini_live.py`](file:///home/user/personal/bolAI/backend/voice/gemini_live.py) implements both `GeminiLiveBridge` (WebSocket Bidi streaming when `GEMINI_API_KEY` and `websockets` are present) and `transcribe_audio_with_gemini` (`POST /api/voice/transcribe` fallback for `MediaRecorder` audio).
  - [`backend/voice/twilio_handler.py`](file:///home/user/personal/bolAI/backend/voice/twilio_handler.py) exposes `POST /twilio/voice` (TwiML `<Connect><Stream>`) and `/ws/twilio-stream` using pure-Python G.711 μ-law ↔ PCM16 encoding/decoding and 24 kHz→8 kHz downsampling (Python 3.11–3.14 compatible, zero `audioop` dependency), RMS speech-onset barge-in, 5-second `SilenceTimer`, and Twilio REST SMS delivery.
- **Pure-Python Dialogue State Machine (`backend/dialogue/`):** All fares, menus, landmarks, driver plates, and confirmation gates are resolved deterministically against [`fixtures.json`](file:///home/user/personal/bolAI/fixtures.json) — never fabricated by a generative model.

---

## 2. Core Personas & Ground Truth Domain (`fixtures.json`)

Bounded demo domain in Indirapuram, Ghaziabad:
1. **Ramesh (`+919810000001`):** 58, Haryanvi Hindi + English words; needs explicit verbal read-back of driver name, spaced license plate, and fare.
2. **Lakshmi (`+919810000002`):** 67, slow Tamil; mixed Hindi–Tamil opener gets Hindi, explicit switch (`"தமிழில் பேசுங்கள்"`) moves subsequent turns to Tamil without corrupting active slots, and requires separate address and order confirmation turns.
3. **Vishal (`+919810000003`):** 34, visually impaired, fast Hinglish; triggers vague-pickup resolution (`"Ghar se"`), targeted slot correction (`"Metro nahi, Railway Station"`), and completes within 90 seconds.

Domain fixtures:
- **Landmarks:** `Sai Baba Mandir` (`"mandir"`), `Sharma ji ki Dukaan` (`"kirana"`), `Rajiv Chowk Metro` (`"metro station"`), `Indira Nagar Gate`, `Railway Station` (`"station"`).
- **Rides & Driver:** Auto (₹80, 6 min), Car (₹210, 4 min); Driver Suresh (`HR26 TK 4371`).
- **Restaurants:** *Sharmaji Ka Dhaba* (thali ₹120, dal ₹60, two roti ₹40, 30 min), *Annapurna Mess* (dosa ₹60, idli ₹40, curd rice ₹50, 25 min), *Bhairo Chaat House* (samosa ₹15, pani puri ₹40, aloo tikki ₹30, 20 min).
- **Paperwork (Demo Ration-Card Renewal):** Synthetic citizen `Ram Kumar Sharma`, card `44556677`, `near Sai Baba Mandir`, mobile `9876543210`, mock ID `MOCK-ID-1234`, reference `RC-2024-1251`, demo helpline `1800000000`. Callers can confirm or edit any field on `"Nahi"`.

---

## 3. Implemented Conversational Guardrails (`SPEC.md` §§2–4)

| Rule | Implementation |
| :--- | :--- |
| **Opening Register** | Opens with `"Namaste! வணக்கம்!"`; greets known callers by name and asks new callers for theirs. |
| **Language Switching** | Mixed HI+TA opener → Hindi; English inside Hindi → Hindi; `"தமிழில் பேசுங்கள்"` switches to Tamil; `"Hindi mein boliye"` switches back to Hindi. Pure switch requests re-prompt the active step without overwriting slots. |
| **Respectful Register & Length** | Hindi uses `"aap"` / `"ji"` (no `"tu"` / `"tum"`). Tamil uses polite honorifics (`"நீங்கள்"` / `"-ங்கள்"`). `validate_sentences()` enforces ≤ 15 words per sentence. |
| **Phonetic Read-Back** | Phone & ration card numbers read digit-by-digit (`"4 4 5 5 6 6 7 7"`); plates & references read character-by-character (`"H R 2 6, T K, 4 3 7 1"`, `"R C, 2 0 2 4, 1 2 5 1"`). |
| **Idempotent Booking & Task Lock** | `booking_committed` / `food_ordered` flags prevent double commits on repeated `"Haan"`. Mid-flow task switches prompt to finish or cancel the active task first. |
| **Confidence & Ambiguity Ladder** | Confidence `< 0.7` or obscured audio → narrower retry once → two numbered landmarks (`1. Sai Baba Mandir`, `2. Sharma ji ki Dukaan`). Numbered replies (`"1"`, `"1."`, `"option 2"`) resolve immediately without looping. |
| **Targeted Correction** | `"X nahi, Y"` extracts replacement `Y` for landmarks (`"Metro nahi, Railway Station"`) and rides (`"Auto nahi, Car"`). |
| **5-Second Silence & Callback** | `SilenceTimer` (server-side WS/Twilio + client 5s countdown) re-prompts once, then writes one `callback_records` row (30m expiry) and saves state. |
| **Drop & 30-Min Resume** | Incomplete calls persist in SQLite `dropped_call_sessions` for 30 minutes; redial summarizes state and separates resume consent from booking approval. Completed tasks are not re-queued. |

---

## 4. End-to-End Architecture

```mermaid
flowchart TD
    Browser["React Voice & Sim Dashboard (:3000)<br/>Web Speech ASR/TTS + Barge-In + 5s Timer"]
    Phone["PSTN Caller (Optional Twilio)"]

    subgraph FastAPI ["FastAPI Container (:3000)"]
        SPA["Static Vite SPA (/assets, index.html)"]
        API["REST & WS API (/api/sim/*, /ws/sim/*, /api/voice/transcribe)"]
        Twilio["Twilio Voice (/twilio/voice, /ws/twilio-stream)"]
    end

    subgraph Core ["Deterministic Dialogue Core (Pure Python)"]
        Engine["DialogueEngine & SessionManager"]
        NLU["nlu.py + language.py + formatter.py"]
        Fixtures["fixtures.json"]
        Hygiene["InterruptionController & SilenceTimer"]
    end

    subgraph OptionalCloud ["Key-Gated Voice Layer"]
        Gemini["GeminiLiveBridge & REST Transcribe"]
    end

    DB[("SQLite (data/bolai.db)<br/>receipts, sms_messages, ration_card_drafts,<br/>callback_records, dropped_call_sessions")]

    Browser <-->|"/api/* & /ws/sim/*"| API
    Browser -->|"Static UI"| SPA
    Phone <-->|"mu-law 8kHz"| Twilio
    Twilio <-->|"PCM16"| Gemini
    Gemini <-->|"Text turns"| Engine
    API <--> Engine
    Engine <--> NLU
    Engine <--> Fixtures
    Engine <--> Hygiene
    Engine <--> DB
```

---

## 5. Verification Status (Verified Locally)

1. **Automated Test Suite:**
   ```bash
   python3 -m pytest tests/ -v
   ```
   **Result: 44 / 44 passed** (no duplicate test wrappers; strict step assertions enforced):
   - [`tests/test_acceptance_calls.py`](file:///home/user/personal/bolAI/tests/test_acceptance_calls.py): 5 acceptance calls (`test_call_1` .. `test_call_5`), 106 strict step assertions passing (including 2× `<300ms` barge-in verification in Call 4).
   - [`tests/test_milestone_2.py`](file:///home/user/personal/bolAI/tests/test_milestone_2.py): 5 tests covering repeat/new callers, SQLite roundtrips, real expired-TTL drop exclusion, completed-call drop exclusion, and double-silence callbacks.
   - [`tests/test_milestone_3.py`](file:///home/user/personal/bolAI/tests/test_milestone_3.py): 7 tests covering `InterruptionController` (`<300ms`), `SilenceTimer`, pure-Python G.711 μ-law ↔ PCM16 round-trip, 24 kHz→8 kHz downsampling & RMS, key-gating, `GeminiLiveBridge` pass-through, and pure-ASGI FastAPI integration (`/api/health`, `/api/status`, `/api/sim/start`, `/api/sim/turn`, `/twilio/voice`).
   - [`tests/test_rules.py`](file:///home/user/personal/bolAI/tests/test_rules.py): 27 tests covering formatters, exhaustive template validation (`<=15` words/sentence & `<=1` question across all templates and languages), spaced phone normalization, HI/TA language detection & switch-with-entity preservation, food flow confidence recovery & negative item termination, `"1"` obscured-pickup resolution, `"Auto nahi, Car"` correction, `"2 thali"` quantity tracking, mid-flow task-switch guard, paperwork field editing on `"Nahi"`, and idempotency.
2. **Frontend Build:** `npm run build` in `frontend/` compiles TypeScript + Vite bundle cleanly (`dist/assets/`).

---

## 6. How to Run Locally or via Docker

### Docker (Zero Keys Required for Browser Voice & Simulator)
```bash
cd /home/user/personal/bolAI
docker compose up --build -d
# Open http://localhost:3000 (use Chrome/Edge for Web Speech mic + TTS)
```

### Local Development
```bash
# Terminal 1: API
uvicorn backend.main:app --host 0.0.0.0 --port 3000

# Terminal 2: Tests
python3 -m pytest tests/ -v
```
