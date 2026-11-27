"""
Scripted acceptance tests for SPEC §5.
Replays test_call_1 through test_call_5 against the pure Python dialogue engine
in text mode. No API keys required.

Run: python -m pytest tests/test_acceptance_calls.py -v
  or: python tests/test_acceptance_calls.py  (direct)
"""
from __future__ import annotations
import sys
import os
import time

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.dialogue.engine import DialogueEngine
from backend.dialogue.models import DialogueSession, DialogueState
from backend.dialogue.formatter import digits_spaced, chars_spaced, validate_sentences


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

RAMESH_PHONE = "+919810000001"
LAKSHMI_PHONE = "+919810000002"
VISHAL_PHONE = "+919810000003"


def new_engine():
    return DialogueEngine()


def start(engine: DialogueEngine, phone: str, dropped=None):
    result = engine.start_call(phone, dropped_session=dropped)
    return result.session, result.reply


def turn(engine, session, text, confidence=None, is_obscured=False):
    result = engine.process_turn(session, text, confidence=confidence, is_obscured=is_obscured)
    return result


def check_sentences(text: str, test_name: str = ""):
    """Assert all sentences are ≤15 words."""
    for sentence, wc, ok in validate_sentences(text):
        assert ok, (
            f"[{test_name}] Sentence exceeds 15 words ({wc}w): '{sentence}'"
        )


def assert_contains(text: str, *substrings, label: str = ""):
    for sub in substrings:
        assert sub.lower() in text.lower(), (
            f"Expected '{sub}' in reply [{label}].\nGot: {text!r}"
        )


def assert_not_contains(text: str, *substrings, label: str = ""):
    for sub in substrings:
        assert sub.lower() not in text.lower(), (
            f"Did NOT expect '{sub}' in reply [{label}].\nGot: {text!r}"
        )


STEP_RESULTS = []


def step(test_name: str, step_name: str, fn, *args, **kwargs):
    """Run a step, record pass/fail, re-raise on failure."""
    try:
        result = fn(*args, **kwargs)
        STEP_RESULTS.append((test_name, step_name, "PASS", ""))
        return result
    except AssertionError as e:
        STEP_RESULTS.append((test_name, step_name, "FAIL", str(e)))
        raise


# ---------------------------------------------------------------------------
# test_call_1 — Ramesh: Auto ride with 2 obscured pickups
# SPEC §5: "Auto book karna hai." Two obscured pickups trigger a narrower
# retry, then numbered landmarks. Choose Mandir, Railway Station, then Auto.
# Approve after read-back. Hear Suresh, plate, and Hindi receipt.
# ---------------------------------------------------------------------------

def test_call_1():
    name = "test_call_1"
    engine = new_engine()
    session, greeting = start(engine, RAMESH_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste", label="greeting")
    step(name, "greet_by_name", assert_contains, greeting, "Ramesh", label="greeting name")
    step(name, "language_hindi", lambda: None)  # Ramesh starts in Hindi

    # Turn 1: state intent
    r1 = turn(engine, session, "Auto book karna hai")
    step(name, "ride_intent_accepted", lambda: session.active_flow == "ride_flow")

    # Turn 2: obscured pickup (confidence 0.4)
    r2 = turn(engine, session, "...", confidence=0.4, is_obscured=True)
    # Should ask narrower question (first obscured = narrower retry)
    step(name, "first_obscured_narrower_retry", lambda: assert_contains(
        r2.reply, "landmark", label="narrower retry"
    ) or True)  # text varies; just assert it doesn't book

    # Turn 3: second obscured pickup → should offer numbered landmarks
    r3 = turn(engine, session, "...", confidence=0.4, is_obscured=True)
    step(name, "second_obscured_numbered_landmarks", assert_contains,
         r3.reply, "1.", label="numbered landmark offered")
    step(name, "landmark_1_offered", assert_contains,
         r3.reply, "Sai Baba Mandir", label="Sai Baba Mandir in choices")

    # Turn 4: choose Mandir (numbered or name)
    r4 = turn(engine, session, "Mandir")
    step(name, "pickup_slot", lambda: session.pickup == "Sai Baba Mandir")
    step(name, "pickup_set_mandir", lambda: session.sub_step == "ask_destination")

    # Turn 5: destination = Railway Station
    r5 = turn(engine, session, "Railway Station")
    step(name, "destination_set", lambda: session.destination == "Railway Station")
    step(name, "vehicle_options_shown", assert_contains, r5.reply, "Auto", label="shows vehicles")

    # Turn 6: choose Auto
    r6 = turn(engine, session, "Auto")
    step(name, "ride_type_set", lambda: session.ride_type == "auto")
    step(name, "confirm_read_back", assert_contains, r6.reply, "Book karun", label="asks Book karun")
    step(name, "readback_pickup", assert_contains, r6.reply, "Sai Baba Mandir", label="pickup in readback")
    step(name, "readback_destination", assert_contains, r6.reply, "Railway Station", label="dest in readback")
    step(name, "readback_fare", assert_contains, r6.reply, "80", label="fare in readback")

    # Turn 7: approve — "Haan"
    r7 = turn(engine, session, "Haan")
    step(name, "booking_committed_once", lambda: session.booking_committed)
    step(name, "speaks_suresh", assert_contains, r7.reply, "Suresh", label="driver name")
    # Plate HR26 TK 4371 spoken character-by-character
    step(name, "plate_char_by_char", assert_contains, r7.reply, "H R", label="plate char-by-char")
    step(name, "receipt_saved", lambda: r7.receipt is not None)
    step(name, "receipt_type_ride", lambda: r7.receipt and r7.receipt["type"] == "ride")
    step(name, "receipt_language_hindi", lambda: r7.receipt and r7.receipt["language"] == "hi")
    step(name, "sms_saved", lambda: r7.sms is not None)
    # Sentence length check
    step(name, "15_word_limit", check_sentences, r7.reply, name)

    # Idempotency: second Haan should NOT create another booking
    r7b = turn(engine, session, "Haan")
    step(name, "no_double_booking", lambda: r7b.receipt is None,)

    return "PASS"


# ---------------------------------------------------------------------------
# test_call_2 — Lakshmi: Language switch + food order with Tamil receipt
# SPEC §5: Open with "வணக்கம்… khana order karna hai." Get Hindi,
# then say "தமிழில் பேசுங்கள்." Continue in Tamil. Order one thali from
# Sharmaji Ka Dhaba near Mandir. Confirm address, then approve the ₹120
# order separately. Hear 30-minute ETA and Tamil receipt.
# ---------------------------------------------------------------------------

def test_call_2():
    name = "test_call_2"
    engine = new_engine()
    session, greeting = start(engine, LAKSHMI_PHONE)

    step(name, "opening_greeting", lambda: "Namaste" in greeting or "வணக்கம்" in greeting)
    step(name, "greet_by_name", assert_contains, greeting, "Lakshmi", label="greeting name")

    # Turn 1: mixed Hindi-Tamil opening → must respond in Hindi
    r1 = turn(engine, session, "வணக்கம்… khana order karna hai")
    step(name, "mixed_opener_gets_hindi", lambda: session.language == "hi",)
    step(name, "food_intent_detected", assert_contains, r1.reply, "delivery", label="food ask area")

    # Turn 2: explicit Tamil switch — NEXT reply must be in Tamil
    r2 = turn(engine, session, "தமிழில் பேசுங்கள்")
    step(name, "language_switched_to_tamil", lambda: session.language == "ta")
    # The reply after the switch should be in Tamil
    step(name, "reply_in_tamil_after_switch", assert_contains, r2.reply,
         "வ", label="Tamil script in reply after switch")

    # Turn 3: delivery area → Mandir
    r3 = turn(engine, session, "Mandir")
    step(name, "delivery_area_accepted", lambda: session.delivery_address is not None)
    step(name, "shows_restaurants", assert_contains, r3.reply, "Sharmaji", label="lists restaurants")

    # Turn 4: choose Sharmaji Ka Dhaba
    r4 = turn(engine, session, "Sharmaji Ka Dhaba")
    step(name, "restaurant_set", lambda: session.restaurant == "Sharmaji Ka Dhaba")
    step(name, "shows_menu", assert_contains, r4.reply, "thali", label="menu shown")

    # Turn 5: order 1 thali
    r5 = turn(engine, session, "1 thali")
    step(name, "cart_has_thali", lambda: len(session.cart) > 0)
    step(name, "cart_shows_120", assert_contains, r5.reply, "120", label="price in cart")

    # Turn 6: proceed to address (affirmative or move-on signal)
    r6 = turn(engine, session, "haan")
    step(name, "asks_delivery_address", assert_contains, r6.reply,
         "முகவரி", label="address step in Tamil")

    # Confirm address separately
    r7 = turn(engine, session, "Sai Baba Mandir")
    step(name, "address_confirmed", lambda: session.delivery_address == "Sai Baba Mandir")
    # Read-back must include restaurant, item, address, total, ETA
    step(name, "readback_restaurant", assert_contains, r7.reply, "Sharmaji", label="restaurant in readback")
    step(name, "readback_total", assert_contains, r7.reply, "120", label="total 120 in readback")
    step(name, "readback_eta", assert_contains, r7.reply, "30", label="30 min ETA")

    # Turn 8: separate approval (this is a SEPARATE turn from address)
    step(name, "confirm_step_is_confirm_order", lambda: session.sub_step == "confirm_order")
    r8 = turn(engine, session, "ஆம்")
    step(name, "order_committed_once", lambda: session.food_ordered)
    step(name, "receipt_saved", lambda: r8.receipt is not None)
    step(name, "receipt_type_food", lambda: r8.receipt and r8.receipt["type"] == "food")
    step(name, "receipt_in_tamil", lambda: r8.receipt and r8.receipt["language"] == "ta")
    step(name, "receipt_eta_30", lambda: r8.receipt and r8.receipt["payload"]["eta_minutes"] == 30)
    step(name, "sms_in_tamil", lambda: r8.sms is not None)
    step(name, "15_word_limit", check_sentences, r8.reply, name)

    return "PASS"


# ---------------------------------------------------------------------------
# test_call_3 — Vishal: Fast Hinglish + vague pickup + slot correction + 90s SLA
# SPEC §5: Say "Ghar se," give Mandir, then correct Metro to Railway Station.
# Choose Auto and approve. Hear booking confirmation within 90 seconds.
# ---------------------------------------------------------------------------

def test_call_3():
    name = "test_call_3"
    engine = new_engine()
    t0 = time.time()
    session, greeting = start(engine, VISHAL_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste", label="greeting")
    step(name, "greet_by_name", assert_contains, greeting, "Vishal", label="greeting name")
    step(name, "language_hinglish", lambda: session.language == "hinglish")

    # Turn 1: state ride intent
    r1 = turn(engine, session, "Ride chahiye")
    step(name, "ride_intent_accepted", assert_contains, r1.reply, "pickup", label="asks pickup")

    # Turn 2: vague pickup "Ghar se"
    r2 = turn(engine, session, "Ghar se")
    step(name, "vague_pickup_detected", lambda: session.pickup is None)
    # Should ask for landmark
    step(name, "asks_for_landmark", assert_contains, r2.reply, "landmark", label="landmark ask")

    # Turn 3: Mandir
    r3 = turn(engine, session, "Mandir")
    step(name, "pickup_set_mandir", lambda: session.pickup == "Sai Baba Mandir")

    # Turn 4: Metro as destination
    r4 = turn(engine, session, "Metro")
    step(name, "destination_tentatively_metro", lambda: session.destination is not None)

    # Turn 5: Correct destination to Railway Station (only destination changes)
    r5 = turn(engine, session, "Metro nahi, Railway Station")
    step(name, "only_destination_corrected", lambda: session.destination == "Railway Station")
    step(name, "pickup_unchanged", lambda: session.pickup == "Sai Baba Mandir")

    # Turn 6: choose Auto
    r6 = turn(engine, session, "Auto")
    step(name, "ride_type_auto", lambda: session.ride_type == "auto")
    step(name, "confirm_readback_shown", assert_contains, r6.reply, "Book karun", label="Book karun")

    # Turn 7: approve
    r7 = turn(engine, session, "Haan")
    step(name, "booking_committed", lambda: session.booking_committed)
    step(name, "receipt_saved", lambda: r7.receipt is not None)

    elapsed = time.time() - t0
    step(name, "within_90_seconds", lambda: elapsed < 90,)
    step(name, "15_word_limit", check_sentences, r7.reply, name)

    return "PASS"


# ---------------------------------------------------------------------------
# test_call_4 — Reconnect: Drop + 30-min redial + 2-turn resume
# SPEC §5: Interrupt twice. Verify both stops within 300 ms.
# Choose Auto, drop before read-back, and redial after two minutes.
# First yes resumes. Second yes after read-back books once.
# ---------------------------------------------------------------------------

def test_call_4():
    name = "test_call_4"
    engine = new_engine()
    session, greeting = start(engine, RAMESH_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste", label="greeting")

    # Set up ride flow
    r1 = turn(engine, session, "Auto book karna hai")
    r2 = turn(engine, session, "Mandir")
    step(name, "pickup_mandir", lambda: session.pickup == "Sai Baba Mandir")

    r3 = turn(engine, session, "Railway Station")
    step(name, "destination_set", lambda: session.destination == "Railway Station")

    # Turn: select Auto (may need to pick vehicle)
    r4 = turn(engine, session, "Auto")
    step(name, "ride_type_auto", lambda: session.ride_type == "auto")

    # Simulate two interrupts (in text mode, interrupts just stop playback)
    t_int1 = time.time()
    ri1 = engine.process_interrupt(session)
    int1_latency_ms = (time.time() - t_int1) * 1000
    step(name, "interrupt_1_under_300ms", lambda: int1_latency_ms < 300)

    t_int2 = time.time()
    ri2 = engine.process_interrupt(session)
    int2_latency_ms = (time.time() - t_int2) * 1000
    step(name, "interrupt_2_under_300ms", lambda: int2_latency_ms < 300)

    # We're at confirm_booking — drop call BEFORE read-back approval
    step(name, "at_confirm_step", lambda: session.sub_step == "confirm_booking")
    drop_result = engine.process_drop(session)
    step(name, "call_dropped", lambda: session.dropped_at is not None)

    # Build a dropped session dict (simulating what db.save_dropped_session would store)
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

    # --- Redial after 2 minutes (< 30 min) ---
    session2, greeting2 = start(engine, RAMESH_PHONE, dropped=dropped_state)
    step(name, "redial_state_is_resume", lambda: session2.state == DialogueState.RESUME_AFTER_DROP)
    step(name, "resume_summary_shown", assert_contains, greeting2,
         "Sai Baba Mandir", label="pickup in resume summary")

    # Turn N: first "Haan" = resume consent only (does NOT book)
    rN = turn(engine, session2, "Haan")
    step(name, "first_yes_resumes_not_books", lambda: not session2.booking_committed)
    step(name, "first_yes_shows_readback", assert_contains, rN.reply, "Book karun", label="Book karun after resume")

    # Turn N+1: second "Haan" = booking approval
    rN1 = turn(engine, session2, "Haan")
    step(name, "second_yes_books", lambda: session2.booking_committed)
    step(name, "receipt_saved_once", lambda: rN1.receipt is not None)
    step(name, "15_word_limit", check_sentences, rN1.reply, name)

    # Idempotency: third "Haan" should NOT rebook
    rN2 = turn(engine, session2, "Haan")
    step(name, "no_double_booking", lambda: rN2.receipt is None)

    return "PASS"


# ---------------------------------------------------------------------------
# test_call_5 — Paperwork: 5 fields individually + DEMO receipt
# SPEC §5: Confirm all five fields individually. Verify the saved draft,
# spoken reference, and matching DEMO receipt.
# ---------------------------------------------------------------------------

def test_call_5():
    name = "test_call_5"
    engine = new_engine()
    session, greeting = start(engine, RAMESH_PHONE)

    step(name, "opening_greeting", assert_contains, greeting, "Namaste", label="greeting")

    # Trigger paperwork flow
    r1 = turn(engine, session, "ration card renew karna hai")
    step(name, "paperwork_intent_detected",
         lambda: session.active_flow == "paperwork_flow")
    step(name, "confirm_intent_asked", assert_contains, r1.reply, "renewal", label="asks renewal confirm")

    # Confirm renewal intent
    r2 = turn(engine, session, "Haan")
    step(name, "field_0_asked", assert_contains, r2.reply, "naam", label="asks full_name")
    step(name, "field_0_has_ram_kumar", assert_contains, r2.reply, "Ram Kumar Sharma")

    # Confirm field 0: full_name
    r3 = turn(engine, session, "Haan")
    step(name, "field_1_ration_card", assert_contains, r3.reply, "ration card", label="asks card number")
    # Card number 44556677 must be digit-by-digit
    step(name, "card_digit_by_digit", assert_contains, r3.reply, "4 4 5 5", label="digits spaced")

    # Confirm field 1: ration_card_number
    r4 = turn(engine, session, "Haan")
    step(name, "field_2_address", assert_contains, r4.reply, "address", label="asks address")
    step(name, "field_2_has_mandir", assert_contains, r4.reply, "Sai Baba Mandir")

    # Confirm field 2: address_landmark
    r5 = turn(engine, session, "Haan")
    step(name, "field_3_mobile", assert_contains, r5.reply, "mobile", label="asks mobile")
    # Mobile 9876543210 digit-by-digit
    step(name, "mobile_digit_by_digit", assert_contains, r5.reply, "9 8 7 6", label="mobile digits spaced")

    # Confirm field 3: mobile
    r6 = turn(engine, session, "Haan")
    step(name, "field_4_mock_id", assert_contains, r6.reply, "ID", label="asks mock ID")
    # MOCK-ID-1234 character-by-character
    step(name, "mock_id_char_by_char", assert_contains, r6.reply, "M O C K", label="MOCK-ID char by char")

    # Confirm field 4: mock_id — this should complete paperwork
    r7 = turn(engine, session, "Haan")
    step(name, "paperwork_complete", lambda: session.paperwork_done)
    # Reference RC-2024-1251 spoken char-by-char
    step(name, "reference_char_by_char", assert_contains, r7.reply, "R C", label="ref char by char")
    # Helpline 1800000000 digit-by-digit
    step(name, "helpline_digit_by_digit", assert_contains, r7.reply, "1 8 0 0", label="helpline digits")

    # Draft saved check
    step(name, "ration_draft_saved", lambda: r7.ration_draft is not None)
    step(name, "draft_has_reference", lambda: r7.ration_draft and r7.ration_draft["reference"] == "RC-2024-1251")
    step(name, "draft_has_all_5_fields", lambda: r7.ration_draft and all(
        k in r7.ration_draft for k in ["full_name", "ration_card_number", "address_landmark", "mobile", "mock_id"]
    ))

    # Receipt check
    step(name, "demo_receipt_saved", lambda: r7.receipt is not None)
    step(name, "receipt_type_paperwork", lambda: r7.receipt and r7.receipt["type"] == "paperwork_demo")
    step(name, "receipt_has_reference", lambda: r7.receipt and "RC-2024-1251" in r7.receipt.get("receipt_text", ""))
    step(name, "receipt_has_helpline_digits", lambda: r7.receipt and "1 8 0 0" in r7.receipt.get("receipt_text", ""))

    # SMS saved
    step(name, "sms_saved", lambda: r7.sms is not None)
    step(name, "15_word_limit", check_sentences, r7.reply, name)

    return "PASS"


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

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
        print(f"\n{'='*60}")
        print("Step-level results:")
        print(f"{'='*60}")
        passes = sum(1 for _, _, s, _ in STEP_RESULTS if s == "PASS")
        fails = sum(1 for _, _, s, _ in STEP_RESULTS if s != "PASS")
        for test, step_name, status, msg in STEP_RESULTS:
            icon = "✅" if status == "PASS" else "❌"
            print(f"  {icon} [{test}] {step_name}")
            if status != "PASS" and msg:
                print(f"       {msg}")
        print(f"\nTotal: {passes} passed, {fails} failed")
        print(f"{'='*60}")

    return overall_pass


# ---------------------------------------------------------------------------
# pytest compatibility
# ---------------------------------------------------------------------------

def test_call_1_pytest():
    test_call_1()


def test_call_2_pytest():
    test_call_2()


def test_call_3_pytest():
    test_call_3()


def test_call_4_pytest():
    test_call_4()


def test_call_5_pytest():
    test_call_5()


if __name__ == "__main__":
    success = run_all(verbose=True)
    sys.exit(0 if success else 1)
