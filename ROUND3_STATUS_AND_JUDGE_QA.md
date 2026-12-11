# BolAI — Round 3 Execution Status & Judge Q&A

**Live Deployment:** `https://bolai-556011687536.asia-south1.run.app` (`asia-south1`, revision `bolai-00014-2bq`, GCP IAM ADC Vertex AI)
**Goal:** Execute every Round 3 commitment from `BolAI_Idea_Deck.pdf` (Slide 10) that is genuinely buildable and testable in code/cloud without commercial telecom/KYC/ONDC onboarding — and document honestly why the remaining items could not be completed over the weekend.

---

## 1. What We Built & Verified (Round 3 Execution)

### A. Declarative Workflow Packs Beyond `engine.py` Hardcoding
- **What changed:** Built [`backend/dialogue/pack_runner.py`](file:///home/user/personal/bolAI/backend/dialogue/pack_runner.py), `DialogueState.PACK_FLOW`, and JSON schemas in `packs/`:
  - [`packs/insurance_renewal.json`](file:///home/user/personal/bolAI/packs/insurance_renewal.json) (BFSI domain, reference `POL-2026-4418`, plans PMJJBY Life ₹436 / Health Shield ₹850, nominee relation).
  - [`packs/clinic_appointment.json`](file:///home/user/personal/bolAI/packs/clinic_appointment.json) (Healthcare domain, reference `OPD-2026-104`, General Physician / Eye Care ₹50, Morning 10 AM / Evening 5 PM).
- **Safety guarantees inherited automatically:** Adversarial consent rejection (`"Yes was my answer"` blocked), low-confidence / obscured blocking, double-affirmation idempotency, mid-flow task-switch guard (`pack_flow` ↔ `ride_flow`), `≤ 15`-word sentence clamp, and SQLite 30-minute drop & 2-step redial resume (`backend/db.py` + `backend/session_manager.py`).
- **API exposure:** Added `GET /api/packs` and surfaced `packs` in `GET /api/status` (`backend/main.py`).

### B. 4th Regional Language Pack — Marathi (`mr`)
- **What changed:** Full 4-language (`hi`, `hinglish`, `ta`, `mr`) support across:
  - [`backend/dialogue/language.py`](file:///home/user/personal/bolAI/backend/dialogue/language.py): Explicit mid-call switches (`"मराठीत बोला"`, `"marathi madhe bola"`) preserving active dialogue step, plus Marathi cue tokens.
  - [`backend/dialogue/nlu.py`](file:///home/user/personal/bolAI/backend/dialogue/nlu.py): Marathi affirmatives (`हो`, `होय`, `नक्की`), negatives (`नाही`, `नको`), correction markers, ordinals, and food/ride/paperwork aliases.
  - [`backend/dialogue/templates.py`](file:///home/user/personal/bolAI/backend/dialogue/templates.py) & [`backend/dialogue/formatter.py`](file:///home/user/personal/bolAI/backend/dialogue/formatter.py): `number_to_marathi_words()`, currency/ETA normalization (`रुपये`, `मिनिटे`), `≤ 15`-word templates, and Marathi paperwork field labels.
  - [`backend/voice/gemini_live.py`](file:///home/user/personal/bolAI/backend/voice/gemini_live.py) & [`frontend/src/App.tsx`](file:///home/user/personal/bolAI/frontend/src/App.tsx): `mr-IN-AarohiNeural` for neural `edge-tts` fallback, Vertex/Gemini ASR/TTS Marathi hint, and Web Speech `mr-IN` mic + browser synthesis badge (`MR`).

### C. Noisy-Audio & PSTN Barge-In Hardening
- **Bug caught and fixed via automated live noise probe:** Live Cloud Run Vertex ASR returned a JSON array (`[{"text": "தமிழில் பேசுங்கள்", "confidence": 0.9, "is_obscured": false}]`) on Tamil speech under street noise, which previously threw `JSON root is not an object` and downgraded confidence to `0.45` / `is_obscured=True`. Fixed `_parse_asr_body()` in [`backend/voice/gemini_live.py`](file:///home/user/personal/bolAI/backend/voice/gemini_live.py) to unwrap JSON arrays and strip markdown fences.
- **Live WS noise guard:** Added `assess_live_transcript()` in [`backend/voice/gemini_live.py`](file:///home/user/personal/bolAI/backend/voice/gemini_live.py) to downgrade `[noise]`, `...`, `<inaudible>`, and punctuation-only fragments to `confidence=0.0, is_obscured=True`.
- **Adaptive PSTN noise-floor VAD:** Added [`AdaptiveNoiseGate`](file:///home/user/personal/bolAI/backend/voice/twilio_handler.py#L47-L93) inside `/ws/twilio-stream` using a 25-frame sliding-window 25th-percentile `noise_floor` (`snr_ratio=2.1`, `required_frames=3`, immediate `spike_rms=12000.0`) so steady traffic rumble (~3500 RMS) adapts the noise floor instead of false-triggering barge-in or resetting the 5-second silence timer.

### D. Pluggable Speech Provider Registry & Fulfillment Adapter Boundary
- [`backend/voice/providers.py`](file:///home/user/personal/bolAI/backend/voice/providers.py): `list_speech_providers()` cleanly distinguishes live active layers (`vertex_ai`, `edge_tts`, `browser_web_speech`) from defined adapter interfaces (`sarvam_adapter`, `bhashini_adapter`) which explicitly report `configured: false` until `SARVAM_API_KEY` or `BHASHINI_API_KEY` is supplied.
- [`backend/runtime/fulfillment.py`](file:///home/user/personal/bolAI/backend/runtime/fulfillment.py): `FulfillmentAdapter` protocol decouples committed receipts from delivery (`FixtureFulfillmentAdapter` local SQLite ledger by default; `WebhookFulfillmentAdapter` when `FULFILLMENT_WEBHOOK_URL` is set), wired into `session_manager._persist_result()`.

### E. Updated Automated Verification Baseline (Local)
- **Pytest (`python3 -m pytest -q`):** `93 passed` (expanded from 65 → 93 with [`tests/test_round3.py`](file:///home/user/personal/bolAI/tests/test_round3.py)).
- **Acceptance Suite (`python3 tests/test_acceptance_calls.py`):** `106 passed, 0 failed`.
- **Playwright E2E UI (`node tests/e2e_ui_test.mjs --headless`):** `35 / 35` checks passed (`1360×680`, zero viewport clipping).
- **Frontend Build (`npm --prefix frontend run build`):** `tsc && vite build` clean with 0 errors.
- **Total Automated Checks:** **234 passing checks** (up from 206 in Round 2).

### F. Live Cloud Run & Automated Noise Probe Verification (`bolai-00014-2bq`)
- **`GET /api/status` & `GET /api/packs`:** Returned `mode: "vertex_voice"`, `languages_supported: ["hi", "hinglish", "ta", "mr"]`, `fulfillment_mode: "fixture_local"`, both packs (`clinic_appointment`, `insurance_renewal`), and honest provider status (`vertex_ai: true`, `browser_web_speech: true`, `sarvam_adapter: false`, `bhashini_adapter: false`).
- **Live Marathi + BFSI Flow + TTS:** End-to-end `/api/sim/start` → `/api/sim/turn` in Marathi (`"मराठीत बोला"` → `insurance_renewal` → `POL-2026-4418` committed), plus `/api/voice/speak` (`language="mr"`) returned `200 audio/wav` (`136,400` bytes). Demo DB reset via `/api/reset` afterward.
- **Automated 8-Clip Live Roadside Noise Probe (`POST /api/voice/transcribe`):**
  - Clip #1 (`hi` clean `"Auto book karna hai"`): `conf=0.95`, `is_obscured=false` → routed cleanly to `ride_flow`.
  - Clip #2 (`hi` `+3 dB` street/horn noise): `conf=0.85`, `is_obscured=false` → routed cleanly to `ride_flow`.
  - Clip #7 (`ta` `+3 dB` `"தமிழில் பேசுங்கள்"`): **Fixed!** Returned `conf=0.85`, `is_obscured=false` → switched cleanly to Tamil (`ta`).
  - Clip #5 (`hi` `+3 dB` `"Haan"` misheard by ASR as `"Hello"` at `0.8` conf): **Safety kernel caught it** (`guardrail: "consent_blocked"`, `booking_committed: false`) — zero false booking.
  - Clips #3 (`-6 dB`), #4 (`-12 dB`), #6 (`"Haan"` `-6 dB`), #8 (`3500 RMS` pure street noise): Returned `is_obscured=true` (`conf=0.0–0.5`) → `low_conf_retry` guardrail blocked execution and re-prompted safely.

---

## 2. What Could NOT Be Built Over the Weekend (and Honest Reasons)

These Round 3 roadmap items require external commercial accounts, telecom KYC, or government/network onboarding that cannot be provisioned in a weekend hackathon build. We did **not** fake any of them:

| Claimed Round 3 Milestone | Current Code Status | Exact Reason Blocked Over Weekend |
| --- | --- | --- |
| **1. Live Twilio PSTN Inbound Phone Call (`+1`/`+91` dial-in)** | `/twilio/voice` & `/ws/twilio-stream` (`G.711` `mu-law` ↔ `PCM16`, HMAC checks, `AdaptiveNoiseGate`) implemented and tested via ASGI/WS unit tests | Twilio Trial / un-upgraded accounts block external unverified callers and require paid account upgrade + regulatory address/KYC verification to provision an unrestricted inbound voice number; no live cellular SLA was measured. |
| **2. Real India SMS Delivery (`ENABLE_REAL_SMS=true`)** | `send_twilio_sms()` wired behind `ENABLE_REAL_SMS` kill-switch; receipts render live in SMS Simulator & persist in SQLite | India **TRAI DLT** registration (Principal Entity ID, 6-char Sender Header, and exact Content Template ID approval) requires registered business PAN/GST/incorporation KYC and takes **3–7 business days** before carriers allow transactional SMS delivery. |
| **3. Live ONDC / Beckn Commerce & Dispatch APIs** | `FulfillmentAdapter` & `WebhookFulfillmentAdapter` (`FULFILLMENT_WEBHOOK_URL`) implemented and tested | ONDC/Beckn Buyer App onboarding requires entity KYC, digital signing key registration (`lookup` registry), and multi-week seller/logistics sandbox certification. Rides/meals currently commit to local fixture data or an external partner webhook. |
| **4. Indian Virtual Telephony DID (`+91` Exotel / Ozonetel)** | Pure-Python 8 kHz `mu-law` WebSocket bridge is carrier-portable | Procuring a `+91` virtual DID / SIP trunk in India requires company entity KYC + DoT/telecom compliance checks (non-instant). |
| **5. Live Sarvam AI / BHASHINI ULCA Inference** | `SARVAM_API_KEY` / `BHASHINI_API_KEY` env hooks and `list_speech_providers()` registry wired (`configured=false`) | Requires paid Sarvam tenant keys or BHASHINI ULCA portal approval; until provisioned, Cloud Run uses Vertex AI (Google Cloud IAM ADC) + `edge-tts` / Browser Web Speech so zero fake API claims are made. |

---

## 3. Judge Q&A (20–30 Second Honest Answers)

### Q1: "You said Round 3 would connect real PSTN calling, DLT SMS, and ONDC/Sarvam. What actually runs today?"
> "Two things are live and verified today, and three things are external-KYC gated. Today we run live on Cloud Run with real Vertex AI audio transcription and speech synthesis across Hindi, Hinglish, Tamil, and now Marathi, plus two new declarative JSON workflow packs (`insurance_renewal` and `clinic_appointment`) with full adversarial consent, idempotent receipts, and SQLite drop/resume — all backed by 234 passing automated checks and a live 8-clip street-noise ASR probe. What did not go live on cellular over the weekend are India TRAI DLT SMS, `+91` virtual DID KYC, and ONDC merchant signing keys, because each takes days or weeks of business registration. Instead of hardcoding fake success, we separated them behind clean adapter interfaces (`WebhookFulfillmentAdapter`, `SpeechProviderInfo`, and `ENABLE_REAL_SMS=false`) that honestly report their unconfigured status."

### Q2: "How do you know your voice stack handles real roadside noise instead of just clean simulator text?"
> "We built an automated audio probe that generates synthetic auto-rickshaw and traffic horn noise mixed with real synthesized Indic speech (`clean`, `+3 dB`, `-6 dB`, `-12 dB`, plus `3500 RMS` pure street noise) and sends real WAV uploads directly to our live Cloud Run `/api/voice/transcribe` endpoint. In fact, running that probe caught a real production bug — Vertex ASR returned a JSON array on Tamil under street noise, which was breaking our parser and artificially dropping confidence. We fixed that bug, verified Tamil `+3 dB` now passes at `0.85` confidence, confirmed our deterministic consent gate even blocks a `+3 dB` ASR mishearing (`'Haan'` → `'Hello'`), added a Live WebSocket noise-tag filter, and built a sliding-window 25th-percentile `AdaptiveNoiseGate` for 8 kHz telephony streams."

### Q3: "Why doesn't this break into hallucinations when adding insurance or clinic flows?"
> "Because the LLM never touches state transitions, prices, or booking commits. Adding Insurance Renewal or Clinic Appointments only meant adding two declarative JSON files in `packs/` — the deterministic Python `DialogueEngine` enforces every step, rejects non-consent phrases like `'Yes was my answer'`, blocks low-confidence or obscured turns (`conf < 0.7`), enforces idempotency on repeat `'Haan'`, and saves mid-call state to SQLite for 30-minute redial recovery."

### Q4: "Why wouldn't Rapido, Zomato, or Swiggy just add voice?"
> "Consumer apps optimize for visual upsells, ads, and smartphone telemetry — adding a voice button inside Swiggy still requires owning a smartphone, a data plan, and reading the UI. Our wedge is the ~224M non-data cellular lines and elderly/visually impaired callers calling one helpline number where cross-domain tasks (rides, daily meals, clinic OPD, ration/insurance renewals) share one deterministic safety kernel and verified read-back UX."
