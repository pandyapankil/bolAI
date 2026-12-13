"""
Scripted acceptance tests for SPEC §5.
Replays test_call_1 through test_call_5 against the pure Python dialogue engine
in text mode. No API keys required.

Run: python3 -m pytest tests/test_acceptance_calls.py -v
  or: python3 tests/test_acceptance_calls.py
"""
from __future__ import annotations
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.dialogue.engine import DialogueEngine
from backend.dialogue.models import DialogueState
from backend.dialogue.formatter import validate_sentences

RAMESH_PHONE = "+919810000001"
LAKSHMI_PHONE = "+919810000002"
VISHAL_PHONE = "+919810000003"


def new_engine():
    return DialogueEngine()


def start(engine: DialogueEngine, phone: str, dropped=None):
    result = engine.start_call(phone, dropped_session=dropped)
    return result.session, result.reply


def turn(engine, session, text, confidence=None, is_obscured=False):
    return engine.process_turn(session, text, confidence=confidence, is_obscured=is_obscured)


def check_sentences(text: str, test_name: str = ""):
    """Assert all sentences are <=15 words."""
    for sentence, wc, ok in validate_sentences(text):
        assert ok, f"[{test_name}] Sentence exceeds 15 words ({wc}w): '{sentence}'"


def assert_contains(text: str, *substrings, label: str = ""):
    for sub in substrings:
        assert sub.lower() in text.lower(), (
            f"Expected '{sub}' in reply [{label}].\nGot: {text!r}"
        )


STEP_RESULTS = []


def step(test_name: str, step_name: str, fn, *args, **kwargs):
    """Run a check strictly: raises AssertionError if fn raises OR returns False."""
    try:
        result = fn(*args, **kwargs)
        if result is False:
            raise AssertionError(f"[{test_name}] Check '{step_name}' returned False")
        STEP_RESULTS.append((test_name, step_name, "PASS", ""))
        return result
    except AssertionError as e:
        STEP_RESULTS.append((test_name, step_name, "FAIL", str(e)))
        raise


def test_call_1():
    name = "test_call_1"
    engine = new_engine()
    session, greeting = start(engine, RAMESH_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste! வணக்கம்!", label="greeting")
    step(name, "greet_by_name", assert_contains, greeting, "Ramesh", label="greeting name")

    r1 = turn(engine, session, "Auto book karna hai")
    step(name, "ride_intent_accepted", lambda: session.active_flow == "ride_flow")

    r2 = turn(engine, session, "...", confidence=0.4, is_obscured=True)
    step(name, "first_obscured_narrower_retry", assert_contains, r2.reply, "landmark", label="narrower retry")

    r3 = turn(engine, session, "...", confidence=0.4, is_obscured=True)
    step(name, "second_obscured_numbered_landmarks", assert_contains, r3.reply, "1.", label="numbered landmark offered")
    step(name, "landmark_1_offered", assert_contains, r3.reply, "Sai Baba Mandir", label="Sai Baba Mandir in choices")

    r4 = turn(engine, session, "Mandir")
    step(name, "pickup_slot", lambda: session.pickup == "Sai Baba Mandir")
    step(name, "pickup_set_mandir", lambda: session.sub_step == "ask_destination")

    r5 = turn(engine, session, "Railway Station")
    step(name, "destination_set", lambda: session.destination == "Railway Station")
    step(name, "vehicle_options_shown", assert_contains, r5.reply, "Auto", label="shows vehicles")

    r6 = turn(engine, session, "Auto")
    step(name, "ride_type_set", lambda: session.ride_type == "auto")
    step(name, "confirm_read_back", assert_contains, r6.reply, "Book karun", label="asks Book karun")
    step(name, "readback_pickup", assert_contains, r6.reply, "Sai Baba Mandir", label="pickup in readback")
    step(name, "readback_destination", assert_contains, r6.reply, "Railway Station", label="dest in readback")
    step(name, "readback_fare", assert_contains, r6.reply, "80", label="fare in readback")

    r7 = turn(engine, session, "Haan")
    step(name, "booking_committed_once", lambda: session.booking_committed)
    step(name, "speaks_suresh", assert_contains, r7.reply, "Suresh", label="driver name")
    step(name, "plate_char_by_char", assert_contains, r7.reply, "H R", label="plate char-by-char")
    step(name, "receipt_saved", lambda: r7.receipt is not None)
    step(name, "receipt_type_ride", lambda: bool(r7.receipt and r7.receipt["type"] == "ride"))
    step(name, "receipt_language_hindi", lambda: bool(r7.receipt and r7.receipt["language"] == "hi"))
    step(name, "sms_saved", lambda: r7.sms is not None)
    step(name, "15_word_limit", check_sentences, r7.reply, name)

    r7b = turn(engine, session, "Haan")
    step(name, "no_double_booking", lambda: r7b.receipt is None)


def test_call_2():
    name = "test_call_2"
    engine = new_engine()
    session, greeting = start(engine, LAKSHMI_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste! வணக்கம்!", label="greeting")
    step(name, "greet_by_name", assert_contains, greeting, "Lakshmi", label="greeting name")

    # Mixed Hindi-Tamil opening -> Hindi reply asking delivery area
    r1 = turn(engine, session, "வணக்கம்… khana order karna hai")
    step(name, "mixed_opener_gets_hindi", lambda: session.language == "hi")
    step(name, "food_intent_detected", assert_contains, r1.reply, "delivery", label="food ask area")

    # Explicit Tamil switch -> stays at ask_area, asks delivery area in Tamil (must NOT overwrite address!)
    r2 = turn(engine, session, "தமிழில் பேசுங்கள்")
    step(name, "language_switched_to_tamil", lambda: session.language == "ta")
    step(name, "switch_did_not_corrupt_address", lambda: session.delivery_address is None)
    step(name, "reply_in_tamil_after_switch", assert_contains, r2.reply, "டெலிவரி", label="Tamil ask_area")

    # Delivery area -> Mandir -> lists restaurants in Tamil
    r3 = turn(engine, session, "Mandir")
    step(name, "delivery_area_accepted", lambda: session.delivery_address == "Sai Baba Mandir")
    step(name, "shows_restaurants", assert_contains, r3.reply, "Sharmaji", label="lists restaurants")

    r4 = turn(engine, session, "Sharmaji Ka Dhaba")
    step(name, "restaurant_set", lambda: session.restaurant == "Sharmaji Ka Dhaba")
    step(name, "shows_menu", assert_contains, r4.reply, "thali", label="menu shown")

    r5 = turn(engine, session, "1 thali")
    step(name, "cart_has_thali", lambda: len(session.cart) == 1)
    step(name, "cart_shows_120", assert_contains, r5.reply, "120", label="price in cart")

    r6 = turn(engine, session, "haan")
    step(name, "asks_delivery_address", assert_contains, r6.reply, "முகவரி", label="address step in Tamil")

    r7 = turn(engine, session, "Sai Baba Mandir")
    step(name, "address_confirmed", lambda: session.delivery_address == "Sai Baba Mandir")
    step(name, "readback_restaurant", assert_contains, r7.reply, "Sharmaji", label="restaurant in readback")
    step(name, "readback_total", assert_contains, r7.reply, "120", label="total 120 in readback")
    step(name, "readback_eta", assert_contains, r7.reply, "30", label="30 min ETA")

    step(name, "confirm_step_is_confirm_order", lambda: session.sub_step == "confirm_order")
    r8 = turn(engine, session, "ஆம்")
    step(name, "order_committed_once", lambda: session.food_ordered)
    step(name, "receipt_saved", lambda: r8.receipt is not None)
    step(name, "receipt_type_food", lambda: bool(r8.receipt and r8.receipt["type"] == "food"))
    step(name, "receipt_in_tamil", lambda: bool(r8.receipt and r8.receipt["language"] == "ta"))
    step(name, "receipt_eta_30", lambda: bool(r8.receipt and r8.receipt["payload"]["eta_minutes"] == 30))
    step(name, "sms_in_tamil", lambda: r8.sms is not None)
    step(name, "15_word_limit", check_sentences, r8.reply, name)


def test_call_3():
    name = "test_call_3"
    engine = new_engine()
    t0 = time.time()
    session, greeting = start(engine, VISHAL_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste!", label="greeting")
    step(name, "no_tamil_in_hinglish_greeting", lambda: "வணக்கம்" not in greeting)
    step(name, "greet_by_name", assert_contains, greeting, "Vishal", label="greeting name")
    step(name, "language_hinglish", lambda: session.language == "hinglish")

    r1 = turn(engine, session, "Ride chahiye")
    step(name, "ride_intent_accepted", assert_contains, r1.reply, "pickup", label="asks pickup")

    r2 = turn(engine, session, "Ghar se")
    step(name, "vague_pickup_detected", lambda: session.pickup is None)
    step(name, "asks_for_landmark", assert_contains, r2.reply, "landmark", label="landmark ask")

    turn(engine, session, "Mandir")
    step(name, "pickup_set_mandir", lambda: session.pickup == "Sai Baba Mandir")

    turn(engine, session, "Metro")
    step(name, "destination_tentatively_metro", lambda: session.destination == "Rajiv Chowk Metro")

    turn(engine, session, "Metro nahi, Railway Station")
    step(name, "only_destination_corrected", lambda: session.destination == "Railway Station")
    step(name, "pickup_unchanged", lambda: session.pickup == "Sai Baba Mandir")

    r6 = turn(engine, session, "Auto")
    step(name, "ride_type_auto", lambda: session.ride_type == "auto")
    step(name, "confirm_readback_shown", assert_contains, r6.reply, "Book karun", label="Book karun")

    r7 = turn(engine, session, "Haan")
    step(name, "booking_committed", lambda: session.booking_committed)
    step(name, "receipt_saved", lambda: r7.receipt is not None)

    elapsed = time.time() - t0
    step(name, "within_90_seconds", lambda: elapsed < 90)
    step(name, "15_word_limit", check_sentences, r7.reply, name)


def test_call_4():
    import asyncio
    from backend.runtime.audio_hygiene import InterruptionController

    name = "test_call_4"
    engine = new_engine()
    session, greeting = start(engine, RAMESH_PHONE)

    # Interrupt twice and verify both stop playback within 300 ms (SPEC §5 Call 4)
    async def verify_two_interrupts():
        ctrl = InterruptionController()
        latencies = []
        for _ in range(2):
            ctrl.start_playback()
            lat = await ctrl.interrupt(onset_timestamp=time.time())
            latencies.append(lat)
        return latencies

    lats = asyncio.run(verify_two_interrupts())
    step(name, "two_interrupts_under_300ms", lambda: len(lats) == 2 and all(l < 300.0 for l in lats))

    step(name, "opening_greeting", assert_contains, greeting, "Namaste! வணக்கம்!", label="greeting")

    turn(engine, session, "Auto book karna hai")
    turn(engine, session, "Mandir")
    step(name, "pickup_mandir", lambda: session.pickup == "Sai Baba Mandir")

    turn(engine, session, "Railway Station")
    step(name, "destination_set", lambda: session.destination == "Railway Station")

    turn(engine, session, "Auto")
    step(name, "ride_type_auto", lambda: session.ride_type == "auto")
    step(name, "at_confirm_step", lambda: session.sub_step == "confirm_booking")

    engine.process_drop(session)
    step(name, "call_dropped", lambda: session.dropped_at is not None)

    dropped_state = {
        "caller_name": session.caller_name,
        "language": session.language,
        "active_flow": session.active_flow,
        "sub_step": session.sub_step,
        "pickup": session.pickup,
        "destination": session.destination,
        "ride_type": session.ride_type,
        "booking_committed": session.booking_committed,
        "cart": session.cart,
        "delivery_address": session.delivery_address,
        "paper_field_index": session.paper_field_index,
    }

    session2, greeting2 = start(engine, RAMESH_PHONE, dropped=dropped_state)
    step(name, "redial_state_is_resume", lambda: session2.state == DialogueState.RESUME_AFTER_DROP)
    step(name, "resume_summary_shown", assert_contains, greeting2, "Sai Baba Mandir", label="pickup in resume summary")

    rN = turn(engine, session2, "Haan")
    step(name, "first_yes_resumes_not_books", lambda: not session2.booking_committed)
    step(name, "first_yes_shows_readback", assert_contains, rN.reply, "Book karun", label="Book karun after resume")

    rN1 = turn(engine, session2, "Haan")
    step(name, "second_yes_books", lambda: session2.booking_committed)
    step(name, "receipt_saved_once", lambda: rN1.receipt is not None)
    step(name, "15_word_limit", check_sentences, rN1.reply, name)

    rN2 = turn(engine, session2, "Haan")
    step(name, "no_double_booking", lambda: rN2.receipt is None)


def test_call_5():
    name = "test_call_5"
    engine = new_engine()
    session, greeting = start(engine, RAMESH_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste! வணக்கம்!", label="greeting")

    r1 = turn(engine, session, "ration card renew karna hai")
    step(name, "paperwork_intent_detected", lambda: session.active_flow == "paperwork_flow")
    step(name, "confirm_intent_asked", assert_contains, r1.reply, "renewal", label="asks renewal confirm")

    r2 = turn(engine, session, "Haan")
    step(name, "field_0_asked", assert_contains, r2.reply, "naam", label="asks full_name")
    step(name, "field_0_has_ram_kumar", assert_contains, r2.reply, "Ram Kumar Sharma")

    r3 = turn(engine, session, "Haan")
    step(name, "field_1_ration_card", assert_contains, r3.reply, "ration card", label="asks card number")
    step(name, "card_digit_by_digit", assert_contains, r3.reply, "4 4 5 5", label="digits spaced")

    r4 = turn(engine, session, "Haan")
    step(name, "field_2_address", assert_contains, r4.reply, "address", label="asks address")
    step(name, "field_2_has_mandir", assert_contains, r4.reply, "Sai Baba Mandir")

    r5 = turn(engine, session, "Haan")
    step(name, "field_3_mobile", assert_contains, r5.reply, "mobile", label="asks mobile")
    step(name, "mobile_digit_by_digit", assert_contains, r5.reply, "9 8 7 6", label="mobile digits spaced")

    r6 = turn(engine, session, "Haan")
    step(name, "field_4_mock_id", assert_contains, r6.reply, "ID", label="asks mock ID")
    step(name, "mock_id_char_by_char", assert_contains, r6.reply, "M O C K", label="MOCK-ID char by char")

    r7 = turn(engine, session, "Haan")
    step(name, "paperwork_complete", lambda: session.paperwork_done)
    step(name, "reference_char_by_char", assert_contains, r7.reply, "R C", label="ref char by char")
    step(name, "helpline_digit_by_digit", assert_contains, r7.reply, "1 8 0 0", label="helpline digits")

    step(name, "ration_draft_saved", lambda: r7.ration_draft is not None)
    step(name, "draft_has_reference", lambda: bool(r7.ration_draft and r7.ration_draft["reference"] == "RC-2024-1251"))
    step(name, "draft_has_all_5_fields", lambda: bool(r7.ration_draft and all(
        k in r7.ration_draft for k in ["full_name", "ration_card_number", "address_landmark", "mobile", "mock_id"]
    )))

    step(name, "demo_receipt_saved", lambda: r7.receipt is not None)
    step(name, "receipt_type_paperwork", lambda: bool(r7.receipt and r7.receipt["type"] == "paperwork_demo"))
    step(name, "receipt_has_reference", lambda: bool(r7.receipt and "RC-2024-1251" in r7.receipt.get("receipt_text", "")))
    step(name, "receipt_has_helpline_digits", lambda: bool(r7.receipt and "1 8 0 0" in r7.receipt.get("receipt_text", "")))
    step(name, "sms_saved", lambda: r7.sms is not None)
    step(name, "15_word_limit", check_sentences, r7.reply, name)


TESTS = [
    ("test_call_1 (Ramesh — 2x obscured pickup + Auto ride)", test_call_1),
    ("test_call_2 (Lakshmi — language switch + Tamil food order)", test_call_2),
    ("test_call_3 (Vishal — Hinglish + slot correction + 90s SLA)", test_call_3),
    ("test_call_4 (Reconnect — drop + 2-turn resume + idempotency)", test_call_4),
    ("test_call_5 (Paperwork — 5-field + DEMO receipt)", test_call_5),
]


def run_all(verbose: bool = True) -> bool:
    global STEP_RESULTS
    STEP_RESULTS = []
    overall_pass = True

    for label, fn in TESTS:
        try:
            fn()
            status = "PASS"
        except Exception as e:
            status = f"FAIL — {e}"
            overall_pass = False

        if verbose:
            print(f"\n{'='*60}")
            print(f"{'✅' if status == 'PASS' else '❌'}  {label}")
            if status != "PASS":
                print(f"   {status}")

    if verbose:
        passes = sum(1 for _, _, s, _ in STEP_RESULTS if s == "PASS")
        fails = sum(1 for _, _, s, _ in STEP_RESULTS if s != "PASS")
        print(f"\nTotal: {passes} passed, {fails} failed")
    return overall_pass


if __name__ == "__main__":
    success = run_all(verbose=True)
    sys.exit(0 if success else 1)
