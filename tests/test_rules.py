"""
Unit & regression tests for SPEC rules and dialogue edge cases.
"""
from __future__ import annotations
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.dialogue.engine import DialogueEngine
from backend.dialogue.formatter import digits_spaced, chars_spaced, validate_sentences
from backend.dialogue.language import detect_language, is_explicit_tamil_switch
from backend.dialogue.fixtures_loader import resolve_ride, resolve_landmark
from backend.dialogue import nlu
from backend.dialogue import templates as T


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


def test_all_greetings_have_namaste_vanakkam():
    for lang in ("hi", "hinglish", "ta"):
        assert "Namaste! வணக்கம்!" in T.greeting_known("Test", lang)
        assert "Namaste! வணக்கம்!" in T.greeting_unknown(lang)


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


def test_correction_negation_resolves_replacement():
    assert resolve_ride("Auto nahi, Car").type == "car"
    assert resolve_landmark("Metro nahi, Railway Station").name == "Railway Station"
    assert resolve_landmark("Station nahi, Metro").name == "Rajiv Chowk Metro"


def test_nlu_short_affirmative_and_numbered_punctuation():
    assert nlu.is_affirmative("haanji")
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
            T.ride_ask_pickup(lang),
            T.ride_ask_pickup_landmark(lang),
            T.ride_obscured_retry(lang),
            T.ride_offer_landmarks(["Sai Baba Mandir", "Sharma ji ki Dukaan"], lang),
            T.ride_ask_destination(lang),
            T.ride_slot_updated("pickup", "Sai Baba Mandir", lang),
            T.ride_slot_updated("destination", "Railway Station", lang),
            T.ride_ambiguous_destination(["Rajiv Chowk Metro", "Railway Station"], lang),
            T.ride_quote_options(RIDES, lang),
            T.ride_confirm_read_back("Sai Baba Mandir", "Railway Station", "auto", 80, lang),
            T.ride_booked(DRIVER["name"], DRIVER["plate"], 6, lang),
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
    for lang in ("hi", "hinglish", "ta"):
        for flow in ("ride_flow", "food_flow", "paperwork_flow"):
            msg = T.resume_summary(flow, "step", {"pickup": "Mandir", "destination": "Station", "restaurant": "Sharmaji Ka Dhaba"}, lang)
            assert msg.startswith("Namaste! வணக்கம்!"), f"Missing opening in {flow}/{lang}: {msg!r}"
