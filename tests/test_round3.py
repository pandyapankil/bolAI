"""
Round 3 verification test suite (100% offline-deterministic):
- _parse_asr_body() JSON-array unwrapping & markdown-fenced JSON parsing
- assess_live_transcript() Live WS noise/punctuation downgrading
- AdaptiveNoiseGate street-noise floor adaptation, 3-frame burst & single-frame spike
- Marathi ('mr') end-to-end flows: mid-call switch preserving step, ride, food,
  paperwork labels, format_tts_text(..., 'mr'), and <=15-word sentence validation
- Declarative workflow packs (insurance_renewal, clinic_appointment):
  numbered/alias slot selection, adversarial 'Yes was my answer' refusal,
  low_conf/is_obscured gating, double-affirmation idempotency, mid-flow task-switch guard,
  SQLite drop + 2-turn redial resume, and <=15-word sentence validation
- FulfillmentAdapter (FixtureFulfillmentAdapter, WebhookFulfillmentAdapter) & list_speech_providers()
- FastAPI ASGI checks on GET /api/status and GET /api/packs
"""
from __future__ import annotations

import asyncio
import json
import os
import struct
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend import config, db, session_manager as sm
from backend.dialogue import pack_runner, templates as T
from backend.dialogue.engine import DialogueEngine
from backend.dialogue.fixtures_loader import RIDES, RESTAURANTS, PAPERWORK_FIELDS
from backend.dialogue.formatter import assert_sentences_ok, format_tts_text, validate_sentences
from backend.dialogue.models import DialogueState
from backend.main import app
from backend.runtime.fulfillment import (
    FixtureFulfillmentAdapter,
    WebhookFulfillmentAdapter,
    get_fulfillment_adapter,
)
from backend.voice import gemini_live as gl
from backend.voice.providers import list_speech_providers
from backend.voice.twilio_handler import AdaptiveNoiseGate


async def _asgi_request(
    method: str,
    path: str,
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
):
    clean_path, _, qs = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": clean_path,
        "raw_path": clean_path.encode("ascii"),
        "query_string": qs.encode("ascii"),
        "headers": headers or [],
        "server": ("example.com", 80),
        "client": ("127.0.0.1", 12345),
    }
    sent_messages = []
    body_sent = False

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        sent_messages.append(message)

    await app(scope, receive, send)
    status = next(m["status"] for m in sent_messages if m["type"] == "http.response.start")
    resp_headers = {
        k.decode("latin1").lower(): v.decode("latin1")
        for m in sent_messages
        if m["type"] == "http.response.start"
        for k, v in m.get("headers", [])
    }
    resp_body = b"".join(m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body")
    return status, resp_headers, resp_body


def _json_req(method: str, path: str, payload: dict | None = None):
    raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
    hdrs = [(b"content-type", b"application/json")] if payload is not None else []
    status, resp_hdrs, resp_body = asyncio.run(_asgi_request(method, path, raw, hdrs))
    return status, resp_hdrs, json.loads(resp_body.decode("utf-8"))


def _pcm16_frame(amplitude: int, samples: int = 160) -> bytes:
    return struct.pack(f"<{samples}h", *([amplitude] * samples))


# ---------------------------------------------------------------------------
# 1. ASR JSON-array bugfix & Live transcript noise guard
# ---------------------------------------------------------------------------

def test_parse_asr_body_unwraps_json_array_and_fences():
    tamil_arr = json.dumps([{"text": "தமிழில் பேசுங்கள்", "confidence": 0.9, "is_obscured": False}])
    body_arr = {"candidates": [{"content": {"parts": [{"text": tamil_arr}]}}]}
    parsed = gl._parse_asr_body(body_arr, "gemini-2.5-flash")
    assert parsed is not None
    assert parsed["text"] == "தமிழில் பேசுங்கள்"
    assert parsed["confidence"] == 0.9
    assert parsed["is_obscured"] is False

    fenced = '```json\n[{"text": "रिक्षा पाहिजे", "confidence": 0.88, "is_obscured": false}]\n```'
    body_fenced = {"candidates": [{"content": {"parts": [{"text": fenced}]}}]}
    parsed_fenced = gl._parse_asr_body(body_fenced, "gemini-2.5-flash")
    assert parsed_fenced is not None
    assert parsed_fenced["text"] == "रिक्षा पाहिजे"
    assert parsed_fenced["confidence"] == 0.88
    assert parsed_fenced["is_obscured"] is False


def test_assess_live_transcript_filters_noise_and_punctuation():
    for noise_txt in ("[noise]", "...", "", "   ", "<inaudible>", "?!."):
        conf, obscured = gl.assess_live_transcript(noise_txt)
        assert conf == 0.0
        assert obscured is True

    conf_ok, obscured_ok = gl.assess_live_transcript("haan")
    assert conf_ok is None
    assert obscured_ok is False


# ---------------------------------------------------------------------------
# 2. AdaptiveNoiseGate behavior
# ---------------------------------------------------------------------------

def test_adaptive_noise_gate_floor_burst_and_spike():
    gate = AdaptiveNoiseGate(initial_floor=3500.0)
    street_noise = _pcm16_frame(3500)

    # Warm up window with sustained ~3500 RMS street noise
    for _ in range(10):
        triggered, rms = gate.evaluate(street_noise)
        assert triggered is False
        assert abs(rms - 3500.0) < 1.0

    assert gate.noise_floor >= 3400.0

    # Speech burst > 2.1 * 3500 (~7350) requires 3 consecutive frames
    speech_burst = _pcm16_frame(8500)
    assert gate.evaluate(speech_burst)[0] is False
    assert gate.evaluate(speech_burst)[0] is False
    assert gate.evaluate(speech_burst)[0] is True

    # Single-frame loud spike >= 12000 RMS interrupts immediately
    fresh_gate = AdaptiveNoiseGate()
    spike = _pcm16_frame(14000)
    triggered, rms = fresh_gate.evaluate(spike)
    assert triggered is True
    assert rms >= 12000.0


# ---------------------------------------------------------------------------
# 3. Marathi ('mr') end-to-end flows & sentence validation
# ---------------------------------------------------------------------------

def test_marathi_mid_call_switch_and_ride_booking():
    engine = DialogueEngine()
    start = engine.start_call("+919810000001")
    session = start.session

    # Start ride in Hindi, reach destination step, then switch to Marathi mid-call
    engine.process_turn(session, "Auto book karna hai")
    r_pickup = engine.process_turn(session, "Mandir")
    assert session.sub_step == "ask_destination"
    assert "kahan jaana" in r_pickup.reply.lower()

    r_switch = engine.process_turn(session, "मराठीत बोला")
    assert session.language == "mr"
    assert session.state == DialogueState.RIDE_FLOW
    assert session.sub_step == "ask_destination"
    assert "कुठे जायचे" in r_switch.reply

    r_dest = engine.process_turn(session, "Railway Station")
    assert "रिक्षा" in r_dest.reply and "गाडी" in r_dest.reply

    r_veh = engine.process_turn(session, "रिक्षा")
    assert session.sub_step == "confirm_booking"
    assert "बुक करू का" in r_veh.reply

    r_confirm = engine.process_turn(session, "होय")
    assert session.booking_committed is True
    assert r_confirm.receipt is not None
    assert r_confirm.receipt["language"] == "mr"
    assert "बुकिंग पक्की झाली" in r_confirm.reply


def test_marathi_food_and_paperwork_and_tts_formatter():
    engine = DialogueEngine()
    session = engine.start_call("+919810099111", caller_name="Asha").session

    # Explicit Marathi switch then food flow
    engine.process_turn(session, "मराठीत बोला")
    r_intent = engine.process_turn(session, "जेवण ऑर्डर करायचे आहे")
    assert session.language == "mr"
    assert session.state == DialogueState.FOOD_FLOW
    assert "कुठे पोहोचवायचे" in r_intent.reply

    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Sharmaji Ka Dhaba")
    engine.process_turn(session, "1 thali")
    engine.process_turn(session, "नाही")
    r_addr = engine.process_turn(session, "Sai Baba Mandir")
    assert session.sub_step == "confirm_order"
    assert "ऑर्डर पक्की करू का" in r_addr.reply

    r_done = engine.process_turn(session, "हो")
    assert session.food_ordered is True
    assert r_done.receipt is not None
    assert "ऑर्डर पक्की झाली" in r_done.reply

    # Paperwork labels in Marathi
    p_session = engine.start_call("+919810099222", caller_name="Vikas").session
    engine.process_turn(p_session, "मराठीत बोला")
    engine.process_turn(p_session, "रेशन कार्ड नूतनीकरण")
    r_f0 = engine.process_turn(p_session, "होय")
    assert p_session.state == DialogueState.PAPERWORK_FLOW
    assert "नाव" in r_f0.reply
    r_f1 = engine.process_turn(p_session, "होय")
    assert "रेशन कार्ड नंबर" in r_f1.reply

    # format_tts_text(..., 'mr')
    tts_mr = format_tts_text("बुकिंग पक्की झाली! Auto भाडे ₹80, 6 minutes.", "mr")
    assert "₹" not in tts_mr
    assert "रिक्षा" in tts_mr
    assert "ऐंशी रुपये" in tts_mr
    assert "सहा मिनिटे" in tts_mr


def test_marathi_templates_max_15_words_per_sentence():
    samples = [
        T.greeting_known("रमेश", "mr"),
        T.greeting_unknown("mr"),
        T.ask_service("mr"),
        T.service_obscured_retry("mr"),
        T.ride_ask_pickup("mr"),
        T.ride_ask_pickup_landmark("mr", is_home=True),
        T.ride_ask_pickup_landmark("mr", is_home=False),
        T.ride_confirm_local_landmark("मंदिर", "mr"),
        T.ride_obscured_retry("mr"),
        T.ride_offer_landmarks(["Sai Baba Mandir", "Indirapuram Metro"], "mr"),
        T.ride_out_of_area("mr", "pickup"),
        T.ride_out_of_area("mr", "destination"),
        T.ride_ask_destination("mr"),
        T.ride_slot_updated("pickup", "Sai Baba Mandir", "mr"),
        T.ride_ambiguous_destination(["Gate 1", "Gate 2"], "mr"),
        T.ride_quote_options(RIDES, "mr"),
        T.ride_confirm_read_back("Sai Baba Mandir", "Railway Station", "auto", 80, "mr"),
        T.ride_booked("Suresh", "HR26 TK 4371", 6, "mr", fare=80),
        T.already_booked("mr"),
        T.food_ask_area("mr"),
        T.food_list_restaurants(RESTAURANTS, "mr"),
        T.food_ask_items("Sharmaji Ka Dhaba", "mr"),
        T.food_item_not_on_menu("Sharmaji Ka Dhaba", "mr"),
        T.food_cart_update([("1x Thali", 120)], 120, "mr"),
        T.food_ask_address("mr"),
        T.food_confirm_read_back("Sharmaji Ka Dhaba", [("1x Thali", 120)], "Mandir", 120, 30, "mr"),
        T.food_ordered("Sharmaji Ka Dhaba", 30, "mr"),
        T.paperwork_confirm_intent("mr"),
        T.paperwork_field_question("पूर्ण नाव", "Ramesh Kumar", "mr"),
        T.paperwork_ask_field_edit("पूर्ण नाव", "mr"),
        T.paperwork_all_confirmed("RC-2024-1251", "1800112233", "mr"),
        T.unknown_task_helpline("1800112233", "mr"),
        T.confidence_retry_narrow("pickup", "mr"),
        T.confidence_retry_choices(["एक", "दोन"], "mr"),
        T.silence_reprompt("mr"),
        T.silence_goodbye("mr"),
        T.resume_summary("ride_flow", "ask_destination", {"pickup": "Sai Baba Mandir"}, "mr"),
        T.resume_summary("pack_flow", "confirm_pack", {"pack_title": "विमा पॉलिसी नूतनीकरण"}, "mr"),
        T.resume_declined("mr"),
        T.finish_current_first("pack_flow", "mr"),
    ]
    for s in samples:
        checks = validate_sentences(s)
        for sent, wc, ok in checks:
            assert ok, f"Marathi template exceeded 15 words ({wc}): {sent!r}"


# ---------------------------------------------------------------------------
# 4. Declarative Workflow Packs (insurance_renewal & clinic_appointment)
# ---------------------------------------------------------------------------

def test_declarative_packs_guards_and_completion():
    engine = DialogueEngine()

    # 4a. Insurance Renewal pack via numbered selection & alias + adversarial guards
    s1 = engine.start_call("+919810000001").session
    r1 = engine.process_turn(s1, "Insurance policy renew karni hai")
    assert s1.state == DialogueState.PACK_FLOW
    assert s1.active_pack_id == "insurance_renewal"
    assert "PMJJBY" in r1.reply

    # Low-confidence block during step selection
    r_low = engine.process_turn(s1, "1", confidence=0.3)
    assert r_low.guardrail and r_low.guardrail["kind"] == "low_conf_retry"
    assert s1.pack_step_index == 0

    # Valid choice '1' -> PMJJBY Life
    r2 = engine.process_turn(s1, "1")
    assert s1.pack_slots["plan"] == "PMJJBY Life"
    assert s1.pack_slots["_amount"] == 436
    assert "Spouse" in r2.reply

    # Valid choice via alias -> Spouse
    r3 = engine.process_turn(s1, "wife")
    assert s1.sub_step == "confirm_pack"
    assert s1.pack_slots["nominee_relation"] == "Spouse"
    assert "POL-2026-4418" in r3.reply or "P O L" in r3.reply

    # Adversarial quoted-affirmative must NOT commit
    r_adv = engine.process_turn(s1, "Yes was my answer")
    assert s1.pack_committed is False
    assert r_adv.receipt is None
    assert r_adv.guardrail and r_adv.guardrail["kind"] == "consent_blocked"

    # Low-confidence & obscured confirmation must NOT commit
    r_obs = engine.process_turn(s1, "Haan", confidence=0.95, is_obscured=True)
    assert s1.pack_committed is False
    assert r_obs.receipt is None
    assert r_obs.guardrail and r_obs.guardrail["kind"] == "low_conf_retry"

    # Genuine affirmative commits once
    r_ok = engine.process_turn(s1, "Haan")
    assert s1.pack_committed is True
    assert s1.state == DialogueState.COMPLETED
    assert r_ok.receipt is not None
    assert r_ok.receipt["type"] == "pack:insurance_renewal"
    assert r_ok.receipt["payload"]["reference"] == "POL-2026-4418"

    # Double-affirmation idempotency
    r_dup = engine.process_turn(s1, "Haan")
    assert r_dup.receipt is None
    assert r_dup.guardrail and r_dup.guardrail["kind"] == "idempotent_guard"

    # 4b. Clinic Appointment pack + mid-flow task-switch guard
    s2 = engine.start_call("+919810000001").session
    r_c1 = engine.process_turn(s2, "Doctor appointment chahiye")
    assert s2.active_pack_id == "clinic_appointment"
    assert "General Physician" in r_c1.reply

    # Try switching to ride mid-pack -> blocked until confirmed
    r_sw = engine.process_turn(s2, "Auto book karna hai")
    assert s2.pending_cancel_confirm is True
    assert s2.active_flow == "pack_flow"
    assert "Cancel" in r_sw.reply

    # Decline cancel -> stay in clinic_appointment
    engine.process_turn(s2, "nahi")
    assert s2.active_pack_id == "clinic_appointment"

    # Complete clinic appointment with alias + choice 2
    engine.process_turn(s2, "eye")
    r_c3 = engine.process_turn(s2, "2")
    assert s2.sub_step == "confirm_pack"
    assert s2.pack_slots["department"] == "Eye Care"
    assert s2.pack_slots["time_slot"] == "Evening 5 PM"
    assert "O P D" in r_c3.reply
    r_c4 = engine.process_turn(s2, "haan")
    assert s2.pack_committed is True
    assert r_c4.receipt["payload"]["reference"] == "OPD-2026-104"


def test_pack_prompts_and_readbacks_under_15_words():
    for pid, pack in pack_runner.PACKS.items():
        for lang in ("hi", "hinglish", "ta", "mr"):
            for idx in range(len(pack["steps"])):
                prompt = pack_runner.format_step_prompt(pack, idx, lang)
                assert assert_sentences_ok(prompt), f"Prompt >15 words in {pid}/{lang}/{idx}: {prompt!r}"
            dummy_slots = {s["slot"]: s["options"][0]["value"] for s in pack["steps"]}
            if "amount" in pack["steps"][0]["options"][0]:
                dummy_slots["_amount"] = pack["steps"][0]["options"][0]["amount"]
            rb = pack_runner.format_confirm_read_back(pack, dummy_slots, lang)
            assert assert_sentences_ok(rb), f"Readback >15 words in {pid}/{lang}: {rb!r}"


def test_pack_sqlite_drop_and_two_step_redial_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "round3_pack_resume.db"))
    db.init_db()
    sm._active_sessions.clear()
    sm._silence_timers.clear()

    phone = "+919810055555"
    sess, _, dropped = sm.get_or_start_session(phone, caller_name="Meera")
    assert dropped is None

    sm.process_turn(sess.session_id, "Insurance policy renew karni hai")
    sm.process_turn(sess.session_id, "1")
    sm.process_turn(sess.session_id, "spouse")
    assert sess.sub_step == "confirm_pack"

    drop_res = sm.process_drop(sess.session_id)
    assert drop_res is not None and drop_res.call_ended is True

    # Redial restores pack_flow without committing yet
    sess2, greet2, dropped2 = sm.get_or_start_session(phone)
    assert dropped2 is not None
    assert sess2.state == DialogueState.RESUME_AFTER_DROP
    assert sess2.active_pack_id == "insurance_renewal"
    assert sess2.pack_slots["plan"] == "PMJJBY Life"
    assert "Insurance Policy Renewal" in greet2 or "बीमा पॉलिसी" in greet2

    # Turn 1 after redial: confirm resume -> re-asks confirm_pack WITHOUT committing
    t1 = sm.process_turn(sess2.session_id, "haan")
    assert t1 is not None
    assert sess2.pack_committed is False
    assert t1.receipt is None
    assert t1.guardrail and t1.guardrail["kind"] == "resume_guard"
    assert sess2.sub_step == "confirm_pack"

    # Turn 2 after redial: explicit confirmation -> commits pack receipt
    t2 = sm.process_turn(sess2.session_id, "haan")
    assert t2 is not None
    assert sess2.pack_committed is True
    assert t2.receipt is not None
    assert t2.receipt["payload"]["reference"] == "POL-2026-4418"


# ---------------------------------------------------------------------------
# 5. Fulfillment adapters, Speech providers, and FastAPI endpoints
# ---------------------------------------------------------------------------

def test_fulfillment_adapters_and_speech_providers(monkeypatch):
    local_adapter = FixtureFulfillmentAdapter()
    local_res = local_adapter.dispatch({"type": "ride", "summary": "Test"})
    assert local_res["adapter"] == "fixture_local"
    assert local_res["delivered"] is True

    captured = {}

    class _FakeResp:
        status = 202

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=3.0):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(config, "FULFILLMENT_WEBHOOK_URL", "https://partner.example.test/webhook")

    adapter = get_fulfillment_adapter()
    assert isinstance(adapter, WebhookFulfillmentAdapter)
    wh_res = adapter.dispatch({"type": "pack:insurance_renewal", "summary": "PMJJBY"})
    assert wh_res["adapter"] == "webhook_http"
    assert wh_res["delivered"] is True
    assert wh_res["status_code"] == 202
    assert captured["url"] == "https://partner.example.test/webhook"
    assert captured["body"]["event"] == "bolai.receipt.committed"

    monkeypatch.setattr(config, "SARVAM_API_KEY", "")
    monkeypatch.setattr(config, "BHASHINI_API_KEY", "")
    providers = {p["id"]: p for p in list_speech_providers()}
    assert "mr" in providers["vertex_ai"]["languages"]
    assert providers["sarvam_adapter"]["configured"] is False
    assert providers["bhashini_adapter"]["configured"] is False
    assert "SARVAM_API_KEY" in providers["sarvam_adapter"]["reason"]


def test_api_status_and_packs_endpoints(monkeypatch):
    monkeypatch.setattr(config, "SARVAM_API_KEY", "")
    monkeypatch.setattr(config, "BHASHINI_API_KEY", "")

    st_code, _, st = _json_req("GET", "/api/status")
    assert st_code == 200
    assert "mr" in st["languages_supported"]
    assert len(st["packs"]) == 2
    prov_map = {p["id"]: p for p in st["speech_providers"]}
    assert prov_map["sarvam_adapter"]["configured"] is False
    assert prov_map["bhashini_adapter"]["configured"] is False

    pk_code, _, pk = _json_req("GET", "/api/packs")
    assert pk_code == 200
    pack_ids = {p["pack_id"] for p in pk["packs"]}
    assert pack_ids == {"insurance_renewal", "clinic_appointment"}


# ---------------------------------------------------------------------------
# 6. Release Flow, Voice Recovery (Repeat/Help/Coverage/NoneOfThese),
#    and 3-State Cancellation Guards
# ---------------------------------------------------------------------------

def test_release_journey_mandir_airport_none_station_auto_repeat_haan():
    db.init_db()
    db.reset_demo_data()

    start_code, _, started = _json_req("POST", "/api/sim/start", {"phone": "+919810000003"})
    assert start_code == 200
    sid = started["session_id"]

    # 1. Start ride
    _, _, r1 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "Auto book karna hai", "confidence": 0.98})
    assert r1["session"]["active_flow"] == "ride_flow"
    assert r1["receipt"] is None

    # 2. Pickup = Mandir
    _, _, r2 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "Mandir", "confidence": 0.98})
    assert r2["session"]["pickup"] == "Sai Baba Mandir"
    assert r2["session"]["sub_step"] == "ask_destination"

    # 3. Unknown place "Airport" -> offers numbered local choices (excluding pickup), 0 receipts
    _, _, r3 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "Airport", "confidence": 0.98})
    assert r3["session"]["pickup"] == "Sai Baba Mandir"
    assert r3["session"]["destination"] is None
    assert "1." in r3["reply"]
    assert "Sai Baba Mandir" not in r3["reply"]
    assert len(db.get_receipts()) == 0

    # 4. "none of these" rejects offered places cleanly, preserves pickup, 0 receipts
    _, _, r4 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "none of these", "confidence": 0.98})
    assert r4["session"]["pickup"] == "Sai Baba Mandir"
    assert r4["session"]["destination"] is None
    assert r4["session"]["sub_step"] == "ask_destination"
    assert r4["guardrail"] and r4["guardrail"]["kind"] == "out_of_area_guard"
    assert "demo list" in r4["reply"].lower() or "book nahi hui" in r4["reply"].lower()
    assert len(db.get_receipts()) == 0

    # 5. Valid destination "Railway Station" -> quotes Auto & Car
    _, _, r5 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "Railway Station", "confidence": 0.98})
    assert r5["session"]["pickup"] == "Sai Baba Mandir"
    assert r5["session"]["destination"] == "Railway Station"
    assert "Auto" in r5["reply"] and "80" in r5["reply"]

    # 6. Select "Auto" -> reaches confirmation read-back, still 0 receipts
    _, _, r6 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "Auto", "confidence": 0.98})
    assert r6["session"]["sub_step"] == "confirm_booking"
    assert "Book karun" in r6["reply"]
    assert len(db.get_receipts()) == 0

    # 7. "repeat" replays exact read-back without committing
    _, _, r7 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "repeat", "confidence": 0.98})
    assert r7["reply"] == r6["reply"]
    assert r7["guardrail"] and r7["guardrail"]["kind"] == "repeat_readonly"
    assert r7["session"]["sub_step"] == "confirm_booking"
    assert r7["session"]["booking_committed"] is False
    assert r7["receipt"] is None
    assert len(db.get_receipts()) == 0

    # 8. Final explicit "haan" creates exactly 1 correct receipt
    _, _, r8 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "haan", "confidence": 0.98})
    assert r8["session"]["booking_committed"] is True
    assert r8["receipt"] is not None
    assert r8["receipt"]["type"] == "ride"
    assert r8["receipt"]["payload"]["pickup"] == "Sai Baba Mandir"
    assert r8["receipt"]["payload"]["destination"] == "Railway Station"
    assert len(db.get_receipts()) == 1


def test_cancel_three_states_and_zero_receipt_http_call():
    db.init_db()
    db.reset_demo_data()

    # State 1 (Greeting / no draft): never starts a ride, creates 0 receipts
    _, _, st1 = _json_req("POST", "/api/sim/start", {"phone": "+919810000003"})
    sid1 = st1["session_id"]
    _, _, c1 = _json_req("POST", "/api/sim/turn", {"session_id": sid1, "text": "I want to cancel my ride.", "confidence": 0.98})
    assert c1["session"]["active_flow"] is None
    assert c1["session"]["state"] == DialogueState.GREETING.value
    assert c1["guardrail"] and c1["guardrail"]["kind"] == "cancel_no_active"
    assert len(db.get_receipts()) == 0

    # State 2 (Unconfirmed draft): abandons draft cleanly with 0 receipts
    _json_req("POST", "/api/sim/turn", {"session_id": sid1, "text": "Auto book karna hai", "confidence": 0.98})
    _json_req("POST", "/api/sim/turn", {"session_id": sid1, "text": "Mandir", "confidence": 0.98})
    _, _, c2 = _json_req("POST", "/api/sim/turn", {"session_id": sid1, "text": "I want to cancel my ride.", "confidence": 0.98})
    assert c2["session"]["active_flow"] is None
    assert c2["session"]["pickup"] is None
    assert c2["session"]["state"] == DialogueState.GREETING.value
    assert c2["guardrail"] and c2["guardrail"]["kind"] == "consent_blocked"
    assert len(db.get_receipts()) == 0

    # State 3a (Completed booking inside engine): refuses fake external cancellation, creates 0 extra receipts
    engine = DialogueEngine()
    s_done = engine.start_call("+919810000003").session
    r_done = None
    for t in ("Mandir se Railway Station auto book karo", "haan"):
        r_done = engine.process_turn(s_done, t, confidence=0.98)
    assert r_done is not None and r_done.receipt is not None
    assert s_done.state == DialogueState.COMPLETED
    r_cancel_done = engine.process_turn(s_done, "I want to cancel my ride.", confidence=0.98)
    assert s_done.state == DialogueState.COMPLETED
    assert r_cancel_done.receipt is None
    assert r_cancel_done.guardrail and r_cancel_done.guardrail["kind"] == "cancel_blocked"
    assert "yahan" in r_cancel_done.reply.lower() or "external cancel" in r_cancel_done.reply.lower()

    # State 3b (HTTP session after booking & redial): persists 1 completed receipt, redial cancel does not start new ride
    _, _, st2 = _json_req("POST", "/api/sim/start", {"phone": "+919810000003"})
    sid2 = st2["session_id"]
    _json_req("POST", "/api/sim/turn", {"session_id": sid2, "text": "Mandir se Railway Station auto book karo", "confidence": 0.98})
    _, _, booked = _json_req("POST", "/api/sim/turn", {"session_id": sid2, "text": "haan", "confidence": 0.98})
    assert booked["receipt"] is not None
    assert len(db.get_receipts()) == 1

    _, _, st3 = _json_req("POST", "/api/sim/start", {"phone": "+919810000003"})
    _, _, c3 = _json_req("POST", "/api/sim/turn", {"session_id": st3["session_id"], "text": "I want to cancel my ride.", "confidence": 0.98})
    assert c3["session"]["active_flow"] is None
    assert c3["receipt"] is None
    assert len(db.get_receipts()) == 1


def test_help_coverage_repeat_numbered_choices_and_unknown_pickup():
    db.init_db()
    db.reset_demo_data()
    engine = DialogueEngine()

    # "What can you do?" and "Which places do you cover?" give informative answers, NOT helpline
    s = engine.start_call("+919810000003").session
    r_help = engine.process_turn(s, "What can you do?", confidence=0.98)
    assert "1 8 0 0" not in r_help.reply
    assert "ride" in r_help.reply.lower() and "food" in r_help.reply.lower()
    assert s.active_flow is None and s.state == DialogueState.GREETING

    r_cov = engine.process_turn(s, "Which places do you cover?", confidence=0.98)
    assert "1 8 0 0" not in r_cov.reply
    assert "indirapuram" in r_cov.reply.lower()
    assert s.active_flow is None

    # Unsupported task still uses helpline, while "Book me a cab to the station" still enters ride_flow
    r_unsup = engine.process_turn(s, "Book a flight to London", confidence=0.98)
    assert "1 8 0 0 0 0 0 0 0 0" in r_unsup.reply
    s_cab = engine.start_call("+919810000003").session
    r_cab = engine.process_turn(s_cab, "Book me a cab to the station", confidence=0.98)
    assert s_cab.active_flow == "ride_flow"
    assert s_cab.destination == "Railway Station"
    assert s_cab.sub_step == "ask_pickup" and ("landmark" in r_cab.reply.lower() or "pickup" in r_cab.reply.lower())

    # "I need an auto from HSR Layout" keeps ride intent + offers numbered choices + preserves them on repeat
    s2 = engine.start_call("+919810000003").session
    r_hsr = engine.process_turn(s2, "I need an auto from HSR Layout.", confidence=0.98)
    assert s2.active_flow == "ride_flow"
    assert s2.pickup is None
    assert "1." in r_hsr.reply

    r_rep = engine.process_turn(s2, "Please repeat that more slowly.", confidence=0.98)
    assert r_rep.reply == r_hsr.reply
    assert len(s2.pending_choices) >= 2

    # "none of these" clears offered choices cleanly and lets caller name local landmark
    r_none = engine.process_turn(s2, "none of these", confidence=0.98)
    assert s2.pending_choices == []
    assert "demo list" in r_none.reply.lower() or "book nahi hui" in r_none.reply.lower()

    engine.process_turn(s2, "Mandir", confidence=0.98)
    engine.process_turn(s2, "Railway Station", confidence=0.98)
    r_rb = engine.process_turn(s2, "Auto", confidence=0.98)
    assert s2.sub_step == "confirm_booking"

    # "yes, repeat that" must NOT trigger consent!
    r_yes_rep = engine.process_turn(s2, "yes, repeat that", confidence=0.98)
    assert r_yes_rep.reply == r_rb.reply
    assert s2.booking_committed is False
    assert r_yes_rep.receipt is None
    assert len(db.get_receipts()) == 0


def test_new_recovery_templates_within_15_words():
    for lang in ("hi", "hinglish", "ta", "mr"):
        for txt in (
            T.cancel_no_active(lang),
            T.cancel_draft_abandoned(lang),
            T.cancel_already_confirmed(lang),
            T.capabilities_reply(lang),
            T.coverage_reply(lang),
            T.ride_unknown_place_choices(["Sai Baba Mandir", "Sharma ji ki Dukaan", "Rajiv Chowk Metro"], lang),
            T.ride_none_of_these_rejected(lang),
            T.ride_wait_pending(lang),
        ):
            assert assert_sentences_ok(txt), f"[{lang}] Exceeded 15 words: {validate_sentences(txt)}"


def test_ride_confirm_wait_deferral_precedence_isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "ride_wait_deferral.db"))
    db.init_db()
    db.reset_demo_data()
    sm._active_sessions.clear()
    sm._silence_timers.clear()

    def _start_at_ride_readback():
        _, _, st = _json_req("POST", "/api/sim/start", {"phone": "+919810000003"})
        sid = st["session_id"]
        _, _, r = _json_req(
            "POST",
            "/api/sim/turn",
            {"session_id": sid, "text": "Mandir se Railway Station auto book karo", "confidence": 0.98},
        )
        assert r["session"]["sub_step"] == "confirm_booking"
        assert r["receipt"] is None
        return sid, r["reply"]

    # 1. All 3 explicit wait/deferral phrases override affirmative words, keep route/fare pending, 0 receipts
    for phrase in ("Haan, ruko", "Okay, wait", "Theek hai baad mein"):
        db.reset_demo_data()
        sm._active_sessions.clear()
        sid, readback_reply = _start_at_ride_readback()

        _, _, r_wait = _json_req(
            "POST",
            "/api/sim/turn",
            {"session_id": sid, "text": phrase, "confidence": 0.98},
        )
        assert r_wait["receipt"] is None, f"{phrase!r} created a receipt"
        assert r_wait["call_ended"] is False
        assert r_wait["session"]["state"] == DialogueState.RIDE_FLOW.value
        assert r_wait["session"]["sub_step"] == "confirm_booking"
        assert r_wait["session"]["pickup"] == "Sai Baba Mandir"
        assert r_wait["session"]["destination"] == "Railway Station"
        assert r_wait["session"]["ride_type"] == "auto"
        assert r_wait["session"]["booking_committed"] is False
        assert r_wait["guardrail"] and r_wait["guardrail"]["kind"] == "consent_blocked"
        assert len(db.get_receipts()) == 0

        # 2. Repeat after pause still replays exact route/fare read-back with 0 receipts
        _, _, r_rep = _json_req(
            "POST",
            "/api/sim/turn",
            {"session_id": sid, "text": "repeat", "confidence": 0.98},
        )
        assert r_rep["reply"] == readback_reply
        assert r_rep["guardrail"] and r_rep["guardrail"]["kind"] == "repeat_readonly"
        assert r_rep["receipt"] is None
        assert len(db.get_receipts()) == 0

        # 3. Clear approval after pause books exactly once
        _, _, r_ok = _json_req(
            "POST",
            "/api/sim/turn",
            {"session_id": sid, "text": "Haan", "confidence": 0.98},
        )
        assert r_ok["session"]["booking_committed"] is True
        assert r_ok["receipt"] is not None
        assert r_ok["receipt"]["payload"]["pickup"] == "Sai Baba Mandir"
        assert r_ok["receipt"]["payload"]["destination"] == "Railway Station"
        assert len(db.get_receipts()) == 1

    # 4. Repeated approval on completed ride remains idempotent (1 receipt total)
    engine = DialogueEngine()
    s_idem = engine.start_call("+919810000003").session
    engine.process_turn(s_idem, "Mandir se Railway Station auto book karo", confidence=0.98)
    r_pause = engine.process_turn(s_idem, "Haan, ruko", confidence=0.98)
    assert r_pause.receipt is None and s_idem.sub_step == "confirm_booking"
    r_approve1 = engine.process_turn(s_idem, "Haan", confidence=0.98)
    assert r_approve1.receipt is not None and s_idem.booking_committed is True
    r_approve2 = engine.process_turn(s_idem, "Haan", confidence=0.98)
    assert r_approve2.receipt is None
    assert r_approve2.guardrail and r_approve2.guardrail["kind"] == "idempotent_guard"

    # 5. Cancellation after a wait/deferral abandons pending route with 0 receipts
    db.reset_demo_data()
    sm._active_sessions.clear()
    sid_cancel, _ = _start_at_ride_readback()
    _json_req("POST", "/api/sim/turn", {"session_id": sid_cancel, "text": "Okay, wait", "confidence": 0.98})
    _, _, r_cancel = _json_req(
        "POST",
        "/api/sim/turn",
        {"session_id": sid_cancel, "text": "I want to cancel my ride.", "confidence": 0.98},
    )
    assert r_cancel["receipt"] is None
    assert r_cancel["session"]["active_flow"] is None
    assert r_cancel["session"]["pickup"] is None
    assert r_cancel["session"]["destination"] is None
    assert r_cancel["session"]["state"] == DialogueState.GREETING.value
    assert len(db.get_receipts()) == 0
