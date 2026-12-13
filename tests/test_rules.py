"""
Unit & regression tests for SPEC rules and dialogue edge cases.
"""
from __future__ import annotations
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.dialogue.engine import DialogueEngine
from backend.dialogue.formatter import (
    digits_spaced,
    chars_spaced,
    validate_sentences,
    assert_sentences_ok,
)
from backend.dialogue.language import detect_language, is_explicit_tamil_switch
from backend.dialogue.fixtures_loader import resolve_ride, resolve_landmark
from backend.dialogue import nlu
from backend.dialogue import templates as T
from backend import db, session_manager as sm


def test_digits_spaced():
    assert digits_spaced("44556677") == "4 4 5 5 6 6 7 7"
    assert digits_spaced("9876543210") == "9 8 7 6 5 4 3 2 1 0"
    assert digits_spaced("1800000000") == "1 8 0 0 0 0 0 0 0 0"


def test_chars_spaced():
    result = chars_spaced("HR26 TK 4371")
    assert "H R" in result and "T K" in result


def test_chars_spaced_reference():
    result = chars_spaced("RC-2024-1251")
    assert "R C" in result


def test_sentence_validator_ok():
    results = validate_sentences("Namaste! Aapka naam kya hai?")
    assert all(ok for _, _, ok in results)


def test_sentence_validator_too_long():
    text = "Aap ka naam kya hai aur aap kahan se hai aur kahan jaana chahte hain bilkul?"
    results = validate_sentences(text)
    assert any(not ok for _, _, ok in results)


def test_mixed_hindi_tamil_gets_hindi():
    assert detect_language("வணக்கம்… khana order karna hai", "hi") == "hi"


def test_english_inside_hindi_keeps_hindi():
    assert detect_language("Auto book karna hai", "hi") == "hi"


def test_explicit_tamil_switch():
    assert is_explicit_tamil_switch("தமிழில் பேசுங்கள்")
    assert detect_language("தமிழில் பேசுங்கள்", "hi") == "ta"


def test_explicit_hindi_switch_from_tamil():
    assert detect_language("Hindi mein boliye", "ta") == "hi"


def test_pure_tamil_gets_tamil():
    assert detect_language("ஆம், சரி", "hi") == "ta"


def test_hindi_uses_aap():
    r = T.greeting_known("Ramesh", "hi")
    assert "aap" in r.lower() or "ji" in r.lower()


def test_all_greetings_have_namaste_vanakkam(monkeypatch):
    import re
    ta_re = re.compile(r"[\u0B80-\u0BFF]")
    for lang in ("hi", "ta"):
        assert T.greeting_known("Test", lang).startswith("Namaste! வணக்கம்!")
        assert T.greeting_unknown(lang).startswith("Namaste! வணக்கம்!")
    assert T.greeting_known("Test", "hinglish").startswith("Namaste!") and not ta_re.search(T.greeting_known("Test", "hinglish"))
    assert T.greeting_unknown("hinglish").startswith("Namaste!") and not ta_re.search(T.greeting_unknown("hinglish"))

    # Non-strict mode keeps greetings monolingual per caller language
    monkeypatch.setattr(T.config, "SPEC_STRICT_GREETING", False)
    for lang in ("hi", "hinglish"):
        assert "Namaste!" in T.greeting_known("Test", lang)
        assert not ta_re.search(T.greeting_known("Test", lang))
        assert "Namaste!" in T.greeting_unknown(lang)
        assert not ta_re.search(T.greeting_unknown(lang))
    assert "வணக்கம்!" in T.greeting_known("Test", "ta") and "Namaste" not in T.greeting_known("Test", "ta")
    assert "வணக்கம்!" in T.greeting_unknown("ta") and "Namaste" not in T.greeting_unknown("ta")


def test_hindi_no_tum():
    r = T.greeting_unknown("hi")
    assert " tum " not in r.lower() and " tu " not in r.lower()


def test_unknown_task_helpline():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    r = engine.process_turn(session, "mujhe kuch random help chahiye about xyz")
    assert "1 8 0 0 0 0 0 0 0 0" in r.reply


def test_numbered_choice_after_two_obscured_pickups_does_not_loop():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "Auto book karna hai")
    engine.process_turn(session, "...", confidence=0.4, is_obscured=True)
    r2 = engine.process_turn(session, "...", confidence=0.4, is_obscured=True)
    assert "1." in r2.reply
    r3 = engine.process_turn(session, "1")
    assert session.pickup == "Sai Baba Mandir"
    assert session.sub_step == "ask_destination"
    assert "kahan" in r3.reply.lower()


def test_noisy_pickup_choice_hints_exact_landmark_and_requires_clear_number():
    engine = DialogueEngine()
    session = engine.start_call("+919810000003").session
    engine.process_turn(session, "Auto book karna hai", confidence=0.95)
    engine.process_turn(session, "...", confidence=0.4, is_obscured=True)
    r_menu = engine.process_turn(session, "...", confidence=0.4, is_obscured=True)
    assert "1. Sai Baba Mandir" in r_menu.reply and "2. Sharma ji ki Dukaan" in r_menu.reply
    assert session.pending_slot == "pickup_choice"
    assert session.pickup is None

    # Obscured / low-conf exact alias match names the landmark + bare number without setting pickup or creating receipt
    r_hint1 = engine.process_turn(session, "Mandir", confidence=0.4, is_obscured=True)
    assert r_hint1.reply == "Shayad maine Sai Baba Mandir suna. One boliye ya 1 dabaiye."
    assert "option one" not in r_hint1.reply.lower()
    assert session.pickup is None and session.pending_slot == "pickup_choice" and r_hint1.receipt is None

    r_hint2 = engine.process_turn(session, "kirana", confidence=0.5)
    assert r_hint2.reply == "Shayad maine Sharma ji ki Dukaan suna. Two boliye ya 2 dabaiye."
    assert session.pickup is None and session.pending_slot == "pickup_choice" and r_hint2.receipt is None

    # Unknown, blank, unoffered, or obscured number must NOT select pickup
    for bad_txt, conf, obs in (
        ("", 0.4, True),
        ("...", 0.4, True),
        ("Metro", 0.4, True),
        ("1", 0.4, True),
        ("one", 0.9, True),
        ("2", 0.5, False),
    ):
        r_bad = engine.process_turn(session, bad_txt, confidence=conf, is_obscured=obs)
        assert session.pickup is None, f"Should not set pickup on {bad_txt!r} (conf={conf}, obs={obs})"
        assert session.pending_slot == "pickup_choice"
        assert r_bad.receipt is None

    # Clear bare word ("One") or digit ("2") advances cleanly
    r_ok = engine.process_turn(session, "One", confidence=0.95)
    assert session.pickup == "Sai Baba Mandir"
    assert session.sub_step == "ask_destination"
    assert session.pending_slot is None
    assert r_ok.receipt is None


def test_correction_negation_resolves_replacement():
    assert resolve_ride("Auto nahi, Car").type == "car"
    assert resolve_landmark("Metro nahi, Railway Station").name == "Railway Station"
    assert resolve_landmark("Station nahi, Metro").name == "Rajiv Chowk Metro"


def test_nlu_short_affirmative_and_numbered_punctuation():
    assert nlu.is_affirmative("haanji")
    assert nlu.is_affirmative("हाँ")
    assert not nlu.is_affirmative("Haan ji, nahi book karo")
    assert not nlu.is_affirmative("theek hai, cancel")
    assert not nlu.is_affirmative("haan, வேண்டாம்")
    assert nlu.parse_numbered_choice("1.", ["a", "b"]) == 0
    assert nlu.parse_numbered_choice("option 2", ["a", "b"]) == 1


def test_food_quantity_preserved():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "khana order karna hai")
    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Sharmaji Ka Dhaba")
    r = engine.process_turn(session, "2 thali")
    assert session.cart_total() == 240
    assert "2x thali" in r.reply


def test_mid_flow_task_switch_guard():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "Auto book karna hai")
    r = engine.process_turn(session, "khana order karna hai")
    assert session.active_flow == "ride_flow"
    assert session.pending_cancel_confirm is True
    assert "cancel" in r.reply.lower()


def test_paperwork_field_edit_on_negative():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "ration card renew karna hai")
    engine.process_turn(session, "Haan")  # confirm intent -> asks field 0
    r_no = engine.process_turn(session, "Nahi")
    assert session.paper_editing_field is True
    assert "naam" in r_no.reply.lower()
    r_edit = engine.process_turn(session, "Sita Devi")
    assert "Sita Devi" in r_edit.reply
    engine.process_turn(session, "Haan")  # advances to field 1
    assert session.paper_field_index == 1


def test_ride_no_double_booking():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "Auto book karna hai")
    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Railway Station")
    engine.process_turn(session, "Auto")
    r1 = engine.process_turn(session, "Haan")
    r2 = engine.process_turn(session, "Haan")
    assert r1.receipt is not None
    assert r2.receipt is None


def test_all_templates_15_word_and_single_question_limits():
    from backend.dialogue.fixtures_loader import RIDES, RESTAURANTS, DRIVER, PAPERWORK
    for lang in ("hi", "hinglish", "ta"):
        samples = [
            T.greeting_known("Ramesh", lang),
            T.greeting_unknown(lang),
            T.ask_service(lang),
            T.service_obscured_retry(lang),
            T.confidence_retry_choices(T.service_choice_labels(lang), lang),
            T.ride_ask_pickup(lang),
            T.ride_out_of_area(lang, "pickup"),
            T.ride_out_of_area(lang, "destination"),
            T.ride_ask_pickup_landmark(lang),
            T.ride_ask_pickup_landmark(lang, is_home=True),
            T.ride_confirm_local_landmark("Railway Station", lang),
            T.ride_obscured_retry(lang),
            T.ride_offer_landmarks(["Sai Baba Mandir", "Sharma ji ki Dukaan"], lang),
            T.ride_ask_destination(lang),
            T.ride_slot_updated("pickup", "Sai Baba Mandir", lang),
            T.ride_slot_updated("destination", "Railway Station", lang),
            T.ride_ambiguous_destination(["Rajiv Chowk Metro", "Railway Station"], lang),
            T.ride_quote_options(RIDES, lang),
            T.ride_confirm_read_back("Sai Baba Mandir", "Railway Station", "auto", 80, lang),
            T.ride_booked(DRIVER["name"], DRIVER["plate"], 6, lang),
            T.ride_booked(DRIVER["name"], DRIVER["plate"], 6, lang, fare=80),
            T.already_booked(lang),
            T.food_ask_area(lang),
            T.food_list_restaurants(RESTAURANTS, lang),
            T.food_ask_items("Sharmaji Ka Dhaba", lang),
            T.food_item_not_on_menu("Sharmaji Ka Dhaba", lang),
            T.food_menu_list(RESTAURANTS[0].menu, lang),
            T.food_cart_update([("thali", 120)], 120, lang),
            T.food_ask_address(lang),
            T.food_confirm_read_back("Sharmaji Ka Dhaba", [("thali", 120)], "Sai Baba Mandir", 120, 30, lang),
            T.food_ordered("Sharmaji Ka Dhaba", 30, lang),
            T.paperwork_confirm_intent(lang),
            T.paperwork_field_question("card", "4 4 5 5 6 6 7 7", lang),
            T.paperwork_ask_field_edit("name", lang),
            T.paperwork_all_confirmed(PAPERWORK["reference"], PAPERWORK["helpline"], lang),
            T.unknown_task_helpline(PAPERWORK["helpline"], lang),
            T.receipt_ride(DRIVER["name"], DRIVER["plate"], "Sai Baba Mandir", "Railway Station", 80, 6, lang),
            T.receipt_food("Sharmaji Ka Dhaba", [("thali", 120)], "Sai Baba Mandir", 120, 30, lang),
            T.receipt_paperwork("Ram Kumar Sharma", "44556677", "RC-2024-1251", "1800000000", lang),
            T.confidence_retry_narrow("pickup", lang),
            T.confidence_retry_choices(["Sai Baba Mandir", "Sharma ji ki Dukaan", "Rajiv Chowk Metro"], lang),
            T.silence_reprompt(lang),
            T.silence_goodbye(lang),
            T.resume_summary("ride_flow", "select_vehicle", {"pickup": "Sai Baba Mandir", "destination": "Railway Station"}, lang),
            T.resume_summary("food_flow", "add_items", {"restaurant": "Sharmaji Ka Dhaba"}, lang),
            T.resume_summary("paperwork_flow", "confirm_field_2", {}, lang),
            T.resume_declined(lang),
            T.finish_current_first("ride_flow", lang),
        ]
        for txt in samples:
            assert txt.count("?") <= 1, f"[{lang}] Multiple questions in: {txt!r}"
            for sent, wc, ok in validate_sentences(txt):
                assert ok, f"[{lang}] Exceeds 15 words ({wc}w): {sent!r}"


def test_spaced_phone_lookup_matches_spec_callers():
    from backend.dialogue.fixtures_loader import find_caller_by_phone
    c = find_caller_by_phone("+91 98100 00001")
    assert c is not None and c.name == "Ramesh"
    c2 = find_caller_by_phone("98100 00002")
    assert c2 is not None and c2.name == "Lakshmi"


def test_tamil_switch_with_entity_preserves_slot():
    engine = DialogueEngine()
    session = engine.start_call("+919810000002").session
    engine.process_turn(session, "வணக்கம்… khana order karna hai")
    r = engine.process_turn(session, "தமிழில் பேசுங்கள், Mandir")
    assert session.language == "ta"
    assert session.delivery_address == "Sai Baba Mandir"
    assert session.sub_step == "list_restaurants"
    assert "Sharmaji" in r.reply


def test_food_add_items_negative_and_confirm_address_affirmative():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "khana order karna hai")
    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Sharmaji Ka Dhaba")
    engine.process_turn(session, "1 thali")
    r_no_more = engine.process_turn(session, "nahi")
    assert session.sub_step == "confirm_address"
    assert "address" in r_no_more.reply.lower() or "kahan" in r_no_more.reply.lower()
    r_addr_ok = engine.process_turn(session, "Haan")
    assert session.delivery_address == "Sai Baba Mandir"
    assert session.sub_step == "confirm_order"
    assert "Sai Baba Mandir" in r_addr_ok.reply


def test_food_confidence_recovery_ladder():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "khana order karna hai")
    r1 = engine.process_turn(session, "mumble", confidence=0.4)
    assert session.sub_step == "ask_area"
    assert "samajh" in r1.reply.lower()
    r2 = engine.process_turn(session, "mumble", confidence=0.4)
    assert "1." in r2.reply and "2." in r2.reply
    engine.process_turn(session, "Mandir", confidence=0.95)
    assert session.sub_step == "list_restaurants"
    r3 = engine.process_turn(session, "mumble", confidence=0.4)
    assert "samajh" in r3.reply.lower()
    r4 = engine.process_turn(session, "mumble", confidence=0.4)
    assert "1." in r4.reply and "Sharmaji" in r4.reply


def test_resume_summary_always_starts_with_opening():
    import re
    ta_re = re.compile(r"[\u0B80-\u0BFF]")
    for lang in ("hi", "hinglish", "ta"):
        for flow in ("ride_flow", "food_flow", "paperwork_flow"):
            msg = T.resume_summary(flow, "step", {"pickup": "Mandir", "destination": "Station", "restaurant": "Sharmaji Ka Dhaba"}, lang)
            expected = "வணக்கம்!" if lang == "ta" else "Namaste!"
            assert msg.startswith(expected), f"Missing opening in {flow}/{lang}: {msg!r}"
            if lang != "ta":
                assert not ta_re.search(msg), f"Unexpected Tamil in {lang} resume: {msg!r}"


# ---------------------------------------------------------------------------
# Pass 1 Regression Tests (P0 #1, P0 #2, P0 #3)
# ---------------------------------------------------------------------------

def _setup_ride_at_confirm(engine: DialogueEngine):
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "Auto book karna hai")
    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Railway Station")
    engine.process_turn(session, "Auto")
    assert session.sub_step == "confirm_booking"
    return session


def test_explicit_consent_rejections_and_devanagari_haan():
    db.init_db()
    db.reset_demo_data()

    blocked_cases = [
        ("Haan ji, nahi book karo", None, False),
        ("theek hai, cancel", None, False),
        ("haan, வேண்டாம்", None, False),
        ("Haan", 0.1, False),
        ("Haan", 0.9, True),
    ]
    for text, conf, obscured in blocked_cases:
        engine = DialogueEngine()
        session = _setup_ride_at_confirm(engine)
        r = engine.process_turn(session, text, confidence=conf, is_obscured=obscured)
        assert not session.booking_committed, f"Should not commit on {text!r} (conf={conf}, obscured={obscured})"
        assert r.receipt is None
        assert len(db.get_receipts()) == 0

    # Devanagari "हाँ" with clear confidence books exactly once
    engine = DialogueEngine()
    session = _setup_ride_at_confirm(engine)
    r_ok = engine.process_turn(session, "हाँ", confidence=0.95)
    assert session.booking_committed is True
    assert r_ok.receipt is not None
    r_dup = engine.process_turn(session, "हाँ", confidence=0.95)
    assert r_dup.receipt is None


def test_food_and_paperwork_consent_and_obscured_gating():
    # Food confirm_order refuses mixed negation / obscured speech
    for text, conf, obscured in [
        ("Haan ji, nahi book karo", None, False),
        ("haan, வேண்டாம்", None, False),
        ("Haan", 0.1, False),
        ("Haan", 0.9, True),
    ]:
        engine = DialogueEngine()
        session = engine.start_call("+919810000001").session
        engine.process_turn(session, "khana order karna hai")
        engine.process_turn(session, "Mandir")
        engine.process_turn(session, "Sharmaji Ka Dhaba")
        engine.process_turn(session, "1 thali")
        engine.process_turn(session, "nahi")
        engine.process_turn(session, "Sai Baba Mandir")
        assert session.sub_step == "confirm_order"
        res = engine.process_turn(session, text, confidence=conf, is_obscured=obscured)
        assert not session.food_ordered
        assert res.receipt is None

    # Paperwork obscures / refuses do not advance fields or commit
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "ration card renew karna hai")
    r_obs = engine.process_turn(session, "Haan", confidence=0.1, is_obscured=True)
    assert session.sub_step == "confirm_intent"
    assert not session.paperwork_done
    assert r_obs.receipt is None

    engine.process_turn(session, "हाँ", confidence=0.95)
    assert session.sub_step == "confirm_field_0"
    engine.process_turn(session, "Haan", confidence=0.2)
    assert session.paper_field_index == 0


def test_native_devanagari_and_tamil_full_flows():
    # 1. Pure Devanagari ride flow
    eng_hi = DialogueEngine()
    s_hi = eng_hi.start_call("+919810000001").session
    eng_hi.process_turn(s_hi, "ऑटो बुक करना है")
    assert s_hi.active_flow == "ride_flow"
    eng_hi.process_turn(s_hi, "मंदिर")
    assert s_hi.pickup == "Sai Baba Mandir"
    eng_hi.process_turn(s_hi, "स्टेशन")
    assert s_hi.destination == "Railway Station"
    eng_hi.process_turn(s_hi, "ऑटो")
    assert s_hi.ride_type == "auto"
    r_done_hi = eng_hi.process_turn(s_hi, "हाँ")
    assert s_hi.booking_committed is True
    assert r_done_hi.receipt is not None

    # 2. Pure Devanagari food flow with "दो रोटी"
    eng_food_hi = DialogueEngine()
    s_food_hi = eng_food_hi.start_call("+919810000001").session
    eng_food_hi.process_turn(s_food_hi, "खाना ऑर्डर करना है")
    assert s_food_hi.active_flow == "food_flow"
    eng_food_hi.process_turn(s_food_hi, "मंदिर")
    eng_food_hi.process_turn(s_food_hi, "शर्माजी का ढाबा")
    assert s_food_hi.restaurant == "Sharmaji Ka Dhaba"
    eng_food_hi.process_turn(s_food_hi, "दो रोटी")
    assert s_food_hi.cart_total() == 40
    eng_food_hi.process_turn(s_food_hi, "नहीं")
    assert s_food_hi.sub_step == "confirm_address"
    eng_food_hi.process_turn(s_food_hi, "साईं बाबा मंदिर")
    assert s_food_hi.sub_step == "confirm_order"
    r_food_hi = eng_food_hi.process_turn(s_food_hi, "हाँ")
    assert s_food_hi.food_ordered is True
    assert r_food_hi.receipt is not None

    # 3. Pure Tamil ride flow
    eng_ta = DialogueEngine()
    s_ta = eng_ta.start_call("+919810000002").session
    eng_ta.process_turn(s_ta, "சவாரி வேண்டும்")
    assert s_ta.active_flow == "ride_flow"
    eng_ta.process_turn(s_ta, "கோவில்")
    assert s_ta.pickup == "Sai Baba Mandir"
    eng_ta.process_turn(s_ta, "ரயில் நிலையம்")
    assert s_ta.destination == "Railway Station"
    eng_ta.process_turn(s_ta, "ஆட்டோ")
    assert s_ta.ride_type == "auto"
    r_ta = eng_ta.process_turn(s_ta, "ஆம்")
    assert s_ta.booking_committed is True
    assert r_ta.receipt is not None and r_ta.receipt["language"] == "ta"

    # 4. Pure Tamil food intent
    eng_ta_food = DialogueEngine()
    s_ta_food = eng_ta_food.start_call("+919810000002").session
    eng_ta_food.process_turn(s_ta_food, "எனக்கு உணவு வேண்டும்")
    assert s_ta_food.active_flow == "food_flow"


def test_food_resume_preserves_exact_pending_step_in_sqlite():
    db.init_db()
    db.reset_demo_data()

    # Case A: Drop at add_items -> redial + Haan returns to add_items (not confirm_order)
    s1, _, _ = sm.get_or_start_session("+919810000001")
    sm.process_turn(s1.session_id, "khana order karna hai")
    sm.process_turn(s1.session_id, "Mandir")
    sm.process_turn(s1.session_id, "Sharmaji Ka Dhaba")
    sm.process_turn(s1.session_id, "1 thali")
    assert s1.sub_step == "add_items"
    sm.process_drop(s1.session_id)

    s1_re, _, dropped1 = sm.get_or_start_session("+919810000001")
    assert dropped1 is not None
    r_res1 = sm.process_turn(s1_re.session_id, "Haan")
    assert s1_re.sub_step == "add_items"
    assert not s1_re.food_ordered
    assert r_res1.receipt is None

    # Move forward to confirm_address, then drop -> redial + Haan returns to confirm_address!
    sm.process_turn(s1_re.session_id, "nahi")
    assert s1_re.sub_step == "confirm_address"
    sm.process_drop(s1_re.session_id)

    s2_re, _, dropped2 = sm.get_or_start_session("+919810000001")
    assert dropped2 is not None
    r_res2 = sm.process_turn(s2_re.session_id, "Haan")
    assert s2_re.sub_step == "confirm_address"
    assert not s2_re.food_ordered
    assert r_res2.receipt is None

    # Confirm address -> confirm_order -> Haan books once
    r_addr = sm.process_turn(s2_re.session_id, "Sai Baba Mandir")
    assert s2_re.sub_step == "confirm_order"
    assert r_addr.receipt is None
    r_commit = sm.process_turn(s2_re.session_id, "Haan")
    assert s2_re.food_ordered is True
    assert r_commit.receipt is not None
    assert len(db.get_receipts()) == 1


def test_ride_pickup_slot_correction_and_long_address_word_limit():
    engine = DialogueEngine()
    session = _setup_ride_at_confirm(engine)
    r = engine.process_turn(session, "Pickup Mandir nahi, Metro")
    assert session.pickup == "Rajiv Chowk Metro"
    assert session.destination == "Railway Station"
    assert session.sub_step == "confirm_booking"
    assert not session.booking_committed
    assert r.receipt is None
    assert "Rajiv Chowk Metro" in r.reply and "Railway Station" in r.reply

    # Long free-form delivery address (>20 words) still obeys <=15 spoken words per sentence
    eng_food = DialogueEngine()
    sf = eng_food.start_call("+919810000001").session
    eng_food.process_turn(sf, "khana order karna hai")
    eng_food.process_turn(sf, "Mandir")
    eng_food.process_turn(sf, "Sharmaji Ka Dhaba")
    eng_food.process_turn(sf, "1 thali")
    eng_food.process_turn(sf, "nahi")
    long_addr = (
        "Flat number four zero two fourth floor block B near the big Sai Baba Mandir gate opposite police chowki Indirapuram Ghaziabad Uttar Pradesh"
    )
    r_long = eng_food.process_turn(sf, long_addr)
    assert sf.sub_step == "confirm_order"
    assert assert_sentences_ok(r_long.reply), f"Exceeded 15 words: {validate_sentences(r_long.reply)}"


def test_adversarial_consent_gate_rejects_quoted_question_and_negated_yes():
    engine = DialogueEngine()
    for bad_reply in (
        "do not book, yes",
        "Yes was my answer for pickup",
        "haan ka matlab kya hai",
        "haan?",
    ):
        session = _setup_ride_at_confirm(engine)
        res = engine.process_turn(session, bad_reply)
        assert not session.booking_committed, f"False positive commit on {bad_reply!r}"
        assert res.receipt is None, f"Unexpected receipt on {bad_reply!r}"

    # Clear affirmative right after rejection commits cleanly once
    res_ok = engine.process_turn(session, "Haan")
    assert session.booking_committed is True
    assert res_ok.receipt is not None


def test_ride_final_confirm_requires_whole_reply_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "ride_whole_reply_consent.db"))
    db.init_db()
    db.reset_demo_data()

    # Four non-approving replies that contain "yes", "haan", or "okay" must keep ride pending with 0 receipts
    for non_approval in (
        "Okay, got the fare",
        "Yes, pickup is Mandir",
        "Haan, samajh gaya",
        "Yes, let me think",
    ):
        db.reset_demo_data()
        engine = DialogueEngine()
        session = _setup_ride_at_confirm(engine)
        res = engine.process_turn(session, non_approval, confidence=0.98)
        assert session.state.value == "ride_flow"
        assert session.sub_step == "confirm_booking"
        assert session.pickup == "Sai Baba Mandir"
        assert session.destination == "Railway Station"
        assert session.booking_committed is False
        assert res.receipt is None
        assert res.guardrail and res.guardrail["kind"] == "consent_blocked"
        assert len(db.get_receipts()) == 0

    # Clean whole-reply approvals work and remain idempotent
    for clear_approval in ("haan", "haan, book kar do", "yes, book it"):
        db.reset_demo_data()
        engine = DialogueEngine()
        session = _setup_ride_at_confirm(engine)
        res_book = engine.process_turn(session, clear_approval, confidence=0.98)
        assert session.booking_committed is True
        assert res_book.receipt is not None
        res_dup = engine.process_turn(session, clear_approval, confidence=0.98)
        assert res_dup.receipt is None
        assert res_dup.guardrail and res_dup.guardrail["kind"] == "idempotent_guard"


def test_anonymous_calls_do_not_share_drop_resume():
    db.init_db()
    db.reset_demo_data()

    s1, _, d1 = sm.get_or_start_session("unknown", caller_name=None)
    assert d1 is None
    sm.process_turn(s1.session_id, "Auto book karna hai")
    sm.process_turn(s1.session_id, "Mandir")
    assert s1.pickup == "Sai Baba Mandir"
    sm.process_drop(s1.session_id)

    # Next anonymous call must start completely fresh without inheriting pickup
    s2, g2, d2 = sm.get_or_start_session("unknown", caller_name=None)
    assert d2 is None
    assert s2.pickup is None
    assert "Sai Baba Mandir" not in g2


def test_format_tts_text_consistent_numbers_per_language():
    import re
    from backend.dialogue.formatter import format_tts_text

    # Hindi: all fares, ETAs, list numbers, spaced plates -> Hindi Devanagari number words
    hi_ride = T.ride_quote_options(__import__("backend.dialogue.fixtures_loader", fromlist=["RIDES"]).RIDES, "hi")
    hi_spoken = format_tts_text(hi_ride, "hi")
    assert not re.search(r"\d", hi_spoken), f"Stray ASCII digits in Hindi TTS: {hi_spoken!r}"
    assert "अस्सी रुपये" in hi_spoken and "छह मिनट" in hi_spoken and "दो सौ दस रुपये" in hi_spoken

    hi_booked = format_tts_text(T.ride_booked("Suresh", "HR26 TK 4371", 6, "hi"), "hi")
    assert not re.search(r"\d", hi_booked), f"Stray digits in Hindi booked TTS: {hi_booked!r}"
    assert "दो छह" in hi_booked and "चार तीन सात एक" in hi_booked and "छह मिनट" in hi_booked

    # Tamil: all fares, ETAs, list numbers -> Tamil words, no English "rupees" or "minutes"
    ta_confirm = T.food_confirm_read_back("Sharmaji Ka Dhaba", [("thali", 120)], "Sai Baba Mandir", 120, 30, "ta")
    ta_spoken = format_tts_text(ta_confirm, "ta")
    assert not re.search(r"\d", ta_spoken), f"Stray ASCII digits in Tamil TTS: {ta_spoken!r}"
    assert "நூற்று இருபது ரூபாய்" in ta_spoken and "முப்பது நிமிடம்" in ta_spoken
    assert "rupees" not in ta_spoken.lower() and "thali" not in ta_spoken.lower()

    # Hinglish: consistent English number words
    hg_booked = format_tts_text(T.ride_booked("Suresh", "HR26 TK 4371", 6, "hinglish"), "hinglish")
    assert not re.search(r"\d", hg_booked), f"Stray ASCII digits in Hinglish TTS: {hg_booked!r}"
    assert "two six" in hg_booked and "six minutes" in hg_booked


def test_tamil_templates_have_clean_tamil_text():
    for txt in (
        T.ask_service("ta"),
        T.ride_confirm_read_back("Sai Baba Mandir", "Railway Station", "auto", 80, "ta"),
        T.service_obscured_retry("ta"),
        T.ride_ask_pickup_landmark("ta", is_home=True),
        T.ride_confirm_local_landmark("ரயில் நிலையம்", "ta"),
        T.ride_out_of_area("ta", "pickup"),
        T.ride_out_of_area("ta", "destination"),
        T.ride_booked("Suresh", "HR26 TK 4371", 6, "ta", fare=80),
        T.food_ask_area("ta"),
        T.food_confirm_read_back("Sharmaji Ka Dhaba", [("thali", 120)], "Sai Baba Mandir", 120, 30, "ta"),
        T.food_ordered("Sharmaji Ka Dhaba", 30, "ta"),
        T.paperwork_confirm_intent("ta"),
        T.paperwork_all_confirmed("RC-2024-1251", "1800000000", "ta"),
    ):
        for bad in ("delivery", "confirm", "order", "book", "driver", "ration card", "helpline"):
            assert bad not in txt.lower(), f"English token {bad!r} leaked into Tamil UI text: {txt!r}"
def test_multi_slot_route_and_food_single_turn():
    engine = DialogueEngine()
    # Ride: full route + vehicle in one natural Hindi/Hinglish sentence -> jumps to explicit confirmation read-back
    s1 = engine.start_call("+919810000001").session
    r1 = engine.process_turn(s1, "Mandir se Railway Station auto book karo")
    assert s1.pickup == "Sai Baba Mandir"
    assert s1.destination == "Railway Station"
    assert s1.ride_type == "auto"
    assert s1.sub_step == "confirm_booking"
    assert not s1.booking_committed
    assert r1.receipt is None
    assert r1.guardrail and r1.guardrail["kind"] == "multi_slot_extracted"

    # Destination-only pre-fill -> asks only for missing pickup, then quotes vehicles
    s2 = engine.start_call("+919810000003").session
    r2a = engine.process_turn(s2, "Railway Station jaana hai")
    assert s2.destination == "Railway Station"
    assert s2.sub_step == "ask_pickup"
    r2b = engine.process_turn(s2, "Mandir")
    assert s2.pickup == "Sai Baba Mandir"
    assert s2.sub_step == "select_vehicle"

    # Food: restaurant + quantity + item in one turn -> adds to cart without skipping address/order confirmation
    s3 = engine.start_call("+919810000001").session
    r3 = engine.process_turn(s3, "Sharmaji Ka Dhaba se 2 thali order karna hai")
    assert s3.restaurant == "Sharmaji Ka Dhaba"
    assert s3.cart_total() == 240
    assert s3.sub_step == "add_items"
    assert not s3.food_ordered
    assert r3.guardrail and r3.guardrail["kind"] == "multi_slot_extracted"


def test_guardrail_telemetry_on_consent_block_and_correction():
    engine = DialogueEngine()
    s = _setup_ride_at_confirm(engine)
    r_block = engine.process_turn(s, "Yes was my answer for pickup")
    assert r_block.guardrail and r_block.guardrail["kind"] == "consent_blocked"
    assert s.sub_step == "confirm_booking"
    assert not s.booking_committed and r_block.receipt is None

    r_corr = engine.process_turn(s, "Pickup Mandir nahi, Metro")
    assert r_corr.guardrail and r_corr.guardrail["kind"] == "slot_corrected"
    assert s.pickup == "Rajiv Chowk Metro"
    assert s.destination == "Railway Station"

    # Explicit refusal cancels safely with consent_blocked guardrail and 0 receipts
    r_cancel = engine.process_turn(s, "do not book, yes")
    assert r_cancel.guardrail and r_cancel.guardrail["kind"] == "consent_blocked"
    assert not s.booking_committed and r_cancel.receipt is None



def test_spec_strict_greeting_flag(monkeypatch):
    monkeypatch.setattr(T.config, "SPEC_STRICT_GREETING", True)
    assert T.greeting_known("Ramesh", "hi").startswith("Namaste! வணக்கம்!")
    assert T.greeting_unknown("ta").startswith("Namaste! வணக்கம்!")

def test_vishal_unclear_first_turn_clarifies_and_successful_ride_ends_call():
    from backend import db, session_manager as sm
    from backend.dialogue.models import DialogueState

    db.init_db()
    db.reset_demo_data()

    # 1. Unclear first turn from Vishal -> stays at service selection, NO helpline
    session, greeting, _ = sm.get_or_start_session("+919810000003")
    assert greeting.startswith("Namaste!") and "வணக்கம்!" not in greeting
    assert session.language == "hinglish"

    r_blur1 = sm.process_turn(session.session_id, "...", confidence=0.0, is_obscured=True)
    assert r_blur1 is not None
    assert "1 8 0 0" not in r_blur1.reply
    assert session.state == DialogueState.GREETING
    assert session.sub_step == "ask_service"
    assert session.language == "hinglish"

    # 2. Second unclear turn -> offers numbered choices; then clear intent still routes cleanly
    r_blur2 = sm.process_turn(session.session_id, "...", confidence=0.3, is_obscured=True)
    assert r_blur2 is not None
    assert "1. Ride" in r_blur2.reply
    assert "1 8 0 0" not in r_blur2.reply

    # Can continue with spoken ride request OR numbered choice
    r_ride = sm.process_turn(session.session_id, "Auto book karna hai", confidence=0.95)
    assert r_ride is not None and session.active_flow == "ride_flow"

    sm.process_turn(session.session_id, "Mandir", confidence=0.95)
    sm.process_turn(session.session_id, "Metro", confidence=0.95)
    sm.process_turn(session.session_id, "Metro nahi, Railway Station", confidence=0.95)
    sm.process_turn(session.session_id, "Auto", confidence=0.95)
    r_done = sm.process_turn(session.session_id, "Haan", confidence=0.95)

    assert r_done is not None
    assert r_done.call_ended is True
    assert r_done.receipt is not None and r_done.sms is not None
    assert "Suresh" in r_done.reply and "H R" in r_done.reply and "80" in r_done.reply
    assert len(db.get_receipts()) == 1

    # Session ended cleanly -> no silence callback or extra service menu afterwards
    assert sm.process_silence(session.session_id) is None
    assert db.get_callback_records() == []
    assert db.get_dropped_session("+919810000003") is None


def test_clear_unsupported_first_turn_still_routes_to_helpline():
    engine = DialogueEngine()
    res_start = engine.start_call("+919810000003")
    r_un = engine.process_turn(res_start.session, "Mera bijli ka bill bharwana hai", confidence=0.95)
    assert "1 8 0 0" in r_un.reply


def test_second_miss_numbered_choice_selects_service():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    r2 = engine.process_turn(s, "...", confidence=0.2, is_obscured=True)
    assert "1. Ride" in r2.reply
    r3 = engine.process_turn(s, "1", confidence=1.0)
    assert s.active_flow == "ride_flow"
    assert "pickup" in r3.reply.lower()

def test_silence_reset_after_valid_turn_only_two_consecutive_end_call():
    from backend import db, session_manager as sm

    db.init_db()
    db.reset_demo_data()
    session, _, _ = sm.get_or_start_session("+919810000003")

    # 1st silence -> reprompt, call stays active
    s1 = sm.process_silence(session.session_id)
    assert s1 is not None and s1.call_ended is False
    assert session.silence_timeout_count == 1

    # Valid turn resets silence count back to 0
    t_ride = sm.process_turn(session.session_id, "Auto book karna hai", confidence=0.95)
    assert t_ride is not None and t_ride.call_ended is False
    assert session.silence_timeout_count == 0

    # Next silence is 1st consecutive unanswered prompt again -> must NOT end call
    s2 = sm.process_silence(session.session_id)
    assert s2 is not None and s2.call_ended is False
    assert session.silence_timeout_count == 1
    assert db.get_callback_records() == []

    # 2nd consecutive silence -> ends call & creates callback
    s3 = sm.process_silence(session.session_id)
    assert s3 is not None and s3.call_ended is True
    assert s3.callback_record is not None
    assert len(db.get_callback_records()) == 1


def test_out_of_area_route_jaipur_explains_indirapuram_boundary_and_completes_valid_followup():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session

    # "Jaipur railway station se Hawa Mahal jaana hai" must NOT match local Railway Station
    r1 = engine.process_turn(s, "Jaipur railway station se Hawa Mahal jaana hai", confidence=0.95)
    assert s.active_flow == "ride_flow"
    assert s.pickup is None and s.destination is None
    assert "indirapuram" in r1.reply.lower()
    assert r1.guardrail and r1.guardrail["kind"] == "out_of_area_guard"

    # Follow up with valid Indirapuram route completes cleanly
    r2 = engine.process_turn(s, "Mandir", confidence=0.95)
    assert s.pickup == "Sai Baba Mandir"
    assert s.sub_step == "ask_destination"
    r3 = engine.process_turn(s, "Railway Station", confidence=0.95)
    assert s.destination == "Railway Station"
    assert "Auto" in r3.reply


def test_unfamiliar_city_qualifier_patiala_leaves_pickup_unresolved_and_confirms_local_or_external():
    engine = DialogueEngine()

    # Branch A: Caller says "Patiala railway station se Mandir jaana hai" -> saves Mandir, leaves pickup None, no fare yet
    s1 = engine.start_call("+919810000003").session
    r1 = engine.process_turn(s1, "Patiala railway station se Mandir jaana hai", confidence=0.95)
    assert s1.active_flow == "ride_flow"
    assert s1.pickup is None
    assert s1.destination == "Sai Baba Mandir"
    assert "Indirapuram waala Railway Station, ya kisi aur shehar ka?" in r1.reply
    assert "80" not in r1.reply and "Auto" not in r1.reply

    # Clarifying "Indirapuram waala" commits pickup = Railway Station and quotes vehicles
    r2 = engine.process_turn(s1, "Indirapuram waala", confidence=0.95)
    assert s1.pickup == "Railway Station"
    assert s1.destination == "Sai Baba Mandir"
    assert "Auto" in r2.reply and "80" in r2.reply

    # Branch B: Clarifying "Kisi aur shehar ka" keeps pickup None and shows Indirapuram scope guard
    s2 = engine.start_call("+919810000003").session
    engine.process_turn(s2, "Patiala railway station se Mandir jaana hai", confidence=0.95)
    r_ext = engine.process_turn(s2, "Kisi aur shehar ka", confidence=0.95)
    assert s2.pickup is None
    assert s2.destination == "Sai Baba Mandir"
    assert "indirapuram" in r_ext.reply.lower()
    assert r_ext.guardrail and r_ext.guardrail["kind"] == "out_of_area_guard"
    assert "80" not in r_ext.reply


def test_vague_home_pickup_with_destination_keeps_destination_and_asks_landmark_not_out_of_area():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session

    r1 = engine.process_turn(s, "Ghar se Mandir jaana hai", confidence=0.95)
    assert s.active_flow == "ride_flow"
    assert s.pickup is None
    assert s.destination == "Sai Baba Mandir"
    assert "Aapke ghar ke paas kaunsa landmark hai?" in r1.reply
    assert "demo indirapuram ke liye hai" not in r1.reply.lower()
    assert r1.guardrail is None

    # Supplying local pickup completes route cleanly
    r2 = engine.process_turn(s, "Metro", confidence=0.95)
    assert s.pickup == "Rajiv Chowk Metro"
    assert s.destination == "Sai Baba Mandir"
    assert "Auto" in r2.reply


def test_noisy_destination_menu_excludes_pickup_and_digit_matches_spoken_option():
    e = DialogueEngine()
    s = e.start_call('+919810000003').session
    for text in ('Ride chahiye', 'Mandir'):
        e.process_turn(s, text, confidence=1)
    e.process_turn(s, 'Masjid', confidence=0.5, is_obscured=True)
    options = e.process_turn(s, 'Airport', confidence=0.6)
    expected = s.pending_choices[0].name
    assert s.pickup not in options.reply and expected in options.reply
    e.process_turn(s, '1', confidence=1)
    assert s.destination == expected and s.pickup != s.destination


def test_same_ride_endpoints_require_new_destination_before_approval():
    e = DialogueEngine()
    for turns in [('Ride chahiye', 'Mandir', 'Mandir'), ('Mandir se Mandir auto book karo',)]:
        s = e.start_call('+919810000003').session
        for text in turns:
            result = e.process_turn(s, text, confidence=1)
        assert s.pickup == 'Sai Baba Mandir' and s.destination is None
        assert s.sub_step == 'ask_destination' and result.receipt is None
        assert e.process_turn(s, 'Haan', confidence=1).receipt is None
