"""Phase 3 tests: preference memory, dynamic recommendations, contextual follow-ups, and §9 safety."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend import db, session_manager as sm
from backend.dialogue.engine import DialogueEngine
from backend.dialogue.models import DialogueState


def test_section7_exact_dynamic_recommendation_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "phase3_sec7.db"))
    db.init_db()
    db.reset_demo_data()
    sm._active_sessions.clear()
    sm._silence_timers.clear()

    s, _, _ = sm.get_or_start_session("+919810000003")
    r1 = sm.process_turn(s.session_id, "Mandir se Railway Station jaana hai.", confidence=0.95)
    assert s.sub_step == "select_vehicle" and r1.receipt is None

    # Budget stated in spoken Hindi ("sau rupaye")
    r2 = sm.process_turn(s.session_id, "Mere paas sirf sau rupaye hain.", confidence=0.95)
    assert s.max_budget == 100
    assert "Savera" in r2.reply and "80" in r2.reply
    assert "Raahi" in r2.reply and "95" in r2.reply
    assert "210" not in r2.reply
    assert r2.receipt is None

    # Urgency within budget -> Raahi Auto ₹95, 3 min (not booked)
    r3 = sm.process_turn(s.session_id, "Lekin mujhe jaldi jaana hai.", confidence=0.95)
    assert s.max_budget == 100 and s.ride_priority == "fastest"
    assert "Raahi" in r3.reply and "95" in r3.reply and "3" in r3.reply
    assert s.last_recommended_provider == "Raahi"
    assert r3.receipt is None and s.sub_step == "select_vehicle"

    # Follow-up difference question compares Raahi vs Savera
    r4 = sm.process_turn(s.session_id, "Dusre wale se kitna difference hai?", confidence=0.95)
    assert "₹15" in r4.reply and "3" in r4.reply and r4.receipt is None

    # Priority flip -> cheapest ("Nahi, paise bachane hain") keeps budget & avoids cancellation
    r5 = sm.process_turn(s.session_id, "Nahi, paise bachane hain.", confidence=0.95)
    assert s.max_budget == 100 and s.ride_priority == "cheapest"
    assert "Savera" in r5.reply and "80" in r5.reply and "6" in r5.reply
    assert s.last_recommended_provider == "Savera"
    assert r5.receipt is None and s.sub_step == "select_vehicle"

    # Provider selection -> enters read-back (0 receipts)
    r6 = sm.process_turn(s.session_id, "Theek hai, Savera wala.", confidence=0.95)
    assert s.sub_step == "confirm_booking"
    assert s.ride_provider == "Savera" and s.ride_type == "auto"
    assert "Sai Baba Mandir" in r6.reply and "Railway Station" in r6.reply and "80" in r6.reply
    assert r6.receipt is None and db.get_receipts() == []

    # Wait phrase pauses without booking
    r7 = sm.process_turn(s.session_id, "Haan, ruko.", confidence=0.95)
    assert s.sub_step == "confirm_booking" and not s.booking_committed
    assert r7.receipt is None and db.get_receipts() == []

    # Explicit clear approval commits exactly once
    r8 = sm.process_turn(s.session_id, "Haan, ab book kar do.", confidence=0.95)
    assert s.booking_committed is True and r8.receipt is not None
    assert r8.receipt["payload"]["provider"] == "Savera"
    assert r8.receipt["payload"]["fare"] == 80
    assert len(db.get_receipts()) == 1


def test_budget_before_route_contradictions_and_no_affordable_rides():
    engine = DialogueEngine()

    # Budget & urgency voiced during pickup collection survive until route completes
    s1 = engine.start_call("+919810000003").session
    engine.process_turn(s1, "Ride chahiye", confidence=0.95)
    r_b = engine.process_turn(s1, "Budget 150 hai", confidence=0.95)
    assert s1.max_budget == 150 and s1.sub_step == "ask_pickup" and r_b.receipt is None
    engine.process_turn(s1, "Mandir", confidence=0.95)
    assert s1.max_budget == 150 and s1.sub_step == "ask_destination"
    r_done_route = engine.process_turn(s1, "Railway Station", confidence=0.95)
    assert s1.sub_step == "select_vehicle" and s1.max_budget == 150
    assert "Savera" in r_done_route.reply and "Raahi" in r_done_route.reply and "210" not in r_done_route.reply

    # Contradictory constraints: mandatory Car ("Car hi chahiye") + ₹100 budget explains conflict honestly
    r_conflict = engine.process_turn(s1, "Mere paas sirf 100 rupaye hain", confidence=0.95)
    assert s1.max_budget == 100
    r_car_only = engine.process_turn(s1, "Car hi chahiye", confidence=0.95)
    assert s1.preferred_vehicle == "car"
    assert "100" in r_car_only.reply and "210" in r_car_only.reply
    assert "Book karun" not in r_car_only.reply and r_car_only.receipt is None

    # No affordable rides at ₹50 ("एक सौ" / "पचास" spoken Devanagari too)
    s2 = engine.start_call("+919810000001").session
    engine.process_turn(s2, "Mandir se Station jaana hai", confidence=0.95)
    r_low_b = engine.process_turn(s2, "मेरे पास सिर्फ पचास रुपये हैं", confidence=0.95)
    assert s2.max_budget == 50
    assert "50" in r_low_b.reply and "80" in r_low_b.reply
    assert r_low_b.receipt is None


def test_contextual_followups_unknown_attrs_and_language_switch():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "Mandir se Station jaana hai", confidence=0.95)
    engine.process_turn(s, "Compare fares", confidence=0.95)

    # Ambiguous comparison when all 3 quotes exist without anchor asks which two
    r_ambig = engine.process_turn(s, "Dono mein kya difference hai?", confidence=0.95)
    assert "1." in r_ambig.reply and "2." in r_ambig.reply and r_ambig.receipt is None

    # Unavailable attributes never invented
    r_ac = engine.process_turn(s, "AC wali car hai kya?", confidence=0.95)
    assert "ac" in r_ac.reply.lower() and "nahi" in r_ac.reply.lower()
    r_dur = engine.process_turn(s, "Kitni der mein pahunchenge?", confidence=0.95)
    assert "pickup" in r_dur.reply.lower() and r_dur.receipt is None
    r_rat = engine.process_turn(s, "Driver rating kya hai?", confidence=0.95)
    assert "rating" in r_rat.reply.lower() and "nahi" in r_rat.reply.lower()

    # After choosing Raahi (₹95), follow-ups compare accurately without booking
    engine.process_turn(s, "Raahi", confidence=0.95)
    assert s.sub_step == "confirm_booking"
    assert "Savera" in engine.process_turn(s, "Aur sasta kuch hai?", confidence=0.95).reply
    assert "₹15" in engine.process_turn(s, "Kitne paise bachenge?", confidence=0.95).reply
    assert "Savera" in engine.process_turn(s, "Pehle wala kitne ka tha?", confidence=0.95).reply
    assert s.booking_committed is False

    # Language switch mid-comparison keeps budget/quotes intact
    engine.process_turn(s, "मराठीत बोला", confidence=0.95)
    assert s.language == "mr" and s.sub_step == "confirm_booking" and not s.booking_committed


def test_cancellation_clears_preferences_and_drop_restores_within_session(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "phase3_prefs_life.db"))
    db.init_db()
    db.reset_demo_data()
    sm._active_sessions.clear()
    sm._silence_timers.clear()

    # 1. Drop preserves preferences; resume + approval remain separate turns
    s1, _, _ = sm.get_or_start_session("+919810000003")
    sm.process_turn(s1.session_id, "Mandir se Station jaana hai", confidence=0.95)
    sm.process_turn(s1.session_id, "Mere paas sirf 100 rupaye hain", confidence=0.95)
    sm.process_turn(s1.session_id, "Mujhe jaldi jaana hai", confidence=0.95)
    sm.process_drop(s1.session_id)

    s_re, _, dropped = sm.get_or_start_session("+919810000003")
    assert dropped is not None
    assert s_re.max_budget == 100 and s_re.ride_priority == "fastest"
    r_res = sm.process_turn(s_re.session_id, "Haan", confidence=0.95)
    assert s_re.sub_step == "select_vehicle" and "Raahi" in r_res.reply
    assert r_res.receipt is None and db.get_receipts() == []

    # Cancel clears all session preferences and never persists them against phone number
    sm.process_turn(s_re.session_id, "I want to cancel my ride.", confidence=0.95)
    assert s_re.max_budget is None and s_re.ride_priority is None and s_re.preferred_vehicle is None

    # Starting a brand-new call starts with blank preferences
    sm.process_drop(s_re.session_id)
    s_fresh, _, _ = sm.get_or_start_session("+919810000003")
    assert s_fresh.max_budget is None and s_fresh.ride_priority is None and s_fresh.preferred_vehicle is None


@pytest.mark.parametrize(
    "blocked_reply,conf,obscured",
    [
        ("Haan, ruko", 0.98, False),
        ("Okay, wait", 0.98, False),
        ("Theek hai baad mein", 0.98, False),
        ("Yes, give me a minute", 0.98, False),
        ("Yes, I have a question", 0.98, False),
        ("Yes, tell me the price", 0.98, False),
        ("Haan, kitna kiraya hai?", 0.98, False),
        ("Yes, repeat that", 0.98, False),
        ("Okay, got the fare", 0.98, False),
        ("Haan, samajh gaya", 0.98, False),
        ("Yes was my answer for pickup", 0.98, False),
        ("Don't book", 0.98, False),
        ("Haan", 0.65, False),
        ("Haan", 0.98, True),
    ],
)
def test_section9_all_banned_replies_never_create_booking(tmp_path, monkeypatch, blocked_reply, conf, obscured):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "phase3_sec9.db"))
    db.init_db()
    db.reset_demo_data()
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "Mandir se Railway Station auto book karo", confidence=0.98)
    assert s.sub_step == "confirm_booking"

    res = engine.process_turn(s, blocked_reply, confidence=conf, is_obscured=obscured)
    assert s.booking_committed is False
    assert res.receipt is None
    assert db.get_receipts() == []
