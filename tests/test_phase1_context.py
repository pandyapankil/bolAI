"""Phase 1 regression tests: primary bug, mixed-initiative slots, vehicle memory, and natural ordinals."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend import db, session_manager as sm
from backend.dialogue import nlu
from backend.dialogue.engine import DialogueEngine
from backend.dialogue.formatter import assert_sentences_ok
from backend.dialogue.models import DialogueState


def test_reported_bug_vehicle_correction_preserves_pending_pickup_choices():
    """Exact live transcript from §1 plus natural ordinal follow-up (§4)."""
    engine = DialogueEngine()
    start = engine.start_call("+919810000003")
    session = start.session
    assert start.reply == "Namaste! Vishal bhai, kya help chahiye?"

    engine.process_turn(session, "Auto book karna hai.", confidence=0.95)
    assert session.active_flow == "ride_flow"
    assert session.sub_step == "ask_pickup"
    assert session.preferred_vehicle == "auto"

    r2 = engine.process_turn(session, "...", confidence=0.0, is_obscured=True)
    assert "landmark" in r2.reply.lower()

    r3 = engine.process_turn(session, "...", confidence=0.0, is_obscured=True)
    assert "1. Sai Baba Mandir" in r3.reply and "2. Sharma ji ki Dukaan" in r3.reply
    assert session.pending_slot == "pickup_choice"
    prev_obscured = session.obscured_pickup_count
    prev_retries = session.slot_retry_counts.get("pickup", 0)

    # Caller corrects vehicle preference while pickup choices are pending
    r4 = engine.process_turn(session, "Auto nahi car chahiye.", confidence=0.95)
    assert "demo list mein nahi" not in r4.reply.lower()
    assert "car" in r4.reply.lower()
    assert "1. Sai Baba Mandir" in r4.reply and "2. Sharma ji ki Dukaan" in r4.reply
    assert session.preferred_vehicle == "car"
    assert session.pending_slot == "pickup_choice"
    assert session.pickup is None
    assert session.sub_step == "ask_pickup"
    assert session.obscured_pickup_count == prev_obscured
    assert session.slot_retry_counts.get("pickup", 0) == prev_retries
    assert r4.receipt is None
    assert assert_sentences_ok(r4.reply)

    # Natural ordinal refers to the pending landmark choices and keeps preferred_vehicle = car
    r5 = engine.process_turn(session, "Pehla wala.", confidence=0.95)
    assert session.pickup == "Sai Baba Mandir"
    assert session.preferred_vehicle == "car"
    assert session.pending_slot is None
    assert session.sub_step == "ask_destination"
    assert r5.receipt is None


def test_mixed_initiative_pickup_destination_vehicle_and_confirmation_table():
    engine = DialogueEngine()

    # 1. Pickup step: destination supplied before pickup ("Railway Station jaana hai")
    s1 = engine.start_call("+919810000003").session
    engine.process_turn(s1, "Ride chahiye", confidence=0.95)
    r_dest_first = engine.process_turn(s1, "Railway Station jaana hai", confidence=0.95)
    assert s1.destination == "Railway Station"
    assert s1.pickup is None
    assert s1.sub_step == "ask_pickup"
    assert "pickup" in r_dest_first.reply.lower()
    assert r_dest_first.receipt is None

    # Supplying pickup now jumps cleanly to vehicle choices
    r_pick = engine.process_turn(s1, "Mandir", confidence=0.95)
    assert s1.pickup == "Sai Baba Mandir"
    assert s1.destination == "Railway Station"
    assert s1.sub_step == "select_vehicle"
    assert "Auto" in r_pick.reply and "Car" in r_pick.reply

    # 2. Pickup step: "Mandir se car chahiye" extracts both pickup + vehicle preference
    s2 = engine.start_call("+919810000003").session
    engine.process_turn(s2, "Ride chahiye", confidence=0.95)
    r_pv = engine.process_turn(s2, "Mandir se car chahiye", confidence=0.95)
    assert s2.pickup == "Sai Baba Mandir"
    assert s2.preferred_vehicle == "car"
    assert s2.destination is None
    assert s2.sub_step == "ask_destination"
    assert r_pv.receipt is None

    # Destination step: "Pickup Mandir nahi Metro hai" corrects pickup & keeps asking destination
    r_corr_pick = engine.process_turn(s2, "Pickup Mandir nahi Metro hai", confidence=0.95)
    assert s2.pickup == "Rajiv Chowk Metro"
    assert s2.destination is None
    assert s2.sub_step == "ask_destination"
    assert s2.preferred_vehicle == "car"

    # Destination step: "Auto chahiye" updates preference while keeping asking destination
    r_veh_at_dest = engine.process_turn(s2, "Auto chahiye", confidence=0.95)
    assert s2.preferred_vehicle == "auto"
    assert s2.pickup == "Rajiv Chowk Metro"
    assert s2.destination is None
    assert s2.sub_step == "ask_destination"
    assert r_veh_at_dest.receipt is None

    # Pickup step: "Mandir se Station jaana hai" extracts both endpoints at once
    s3 = engine.start_call("+919810000003").session
    engine.process_turn(s3, "Ride chahiye", confidence=0.95)
    r_both = engine.process_turn(s3, "Mandir se Station jaana hai", confidence=0.95)
    assert s3.pickup == "Sai Baba Mandir"
    assert s3.destination == "Railway Station"
    assert s3.sub_step == "select_vehicle"
    assert r_both.receipt is None

    # Vehicle step: "Station nahi Metro" corrects destination & refreshes vehicle choices
    r_dest_corr = engine.process_turn(s3, "Station nahi Metro", confidence=0.95)
    assert s3.pickup == "Sai Baba Mandir"
    assert s3.destination == "Rajiv Chowk Metro"
    assert s3.sub_step == "select_vehicle"
    assert "Auto" in r_dest_corr.reply

    # Select Auto -> reach confirmation -> "Auto nahi car" changes vehicle with fresh read-back
    engine.process_turn(s3, "Auto", confidence=0.95)
    assert s3.sub_step == "confirm_booking" and s3.ride_type == "auto"
    r_veh_swap = engine.process_turn(s3, "Auto nahi car", confidence=0.95)
    assert s3.ride_type == "car" and s3.preferred_vehicle == "car"
    assert s3.sub_step == "confirm_booking"
    assert "210" in r_veh_swap.reply and r_veh_swap.receipt is None

    # Confirmation: "Kitna kiraya hai?" answers without booking
    r_fare_q = engine.process_turn(s3, "Kitna kiraya hai?", confidence=0.95)
    assert "210" in r_fare_q.reply and r_fare_q.receipt is None and not s3.booking_committed

    # Confirmation: "Pickup change karna hai" asks specifically for pickup while keeping destination
    r_edit_pick = engine.process_turn(s3, "Pickup change karna hai", confidence=0.95)
    assert s3.sub_step == "ask_pickup" and s3.pickup is None
    assert s3.destination == "Rajiv Chowk Metro" and s3.preferred_vehicle == "car"
    assert "pickup" in r_edit_pick.reply.lower() and r_edit_pick.receipt is None

    # Supply Mandir -> select Car -> Confirmation: "Drop location change karni hai"
    engine.process_turn(s3, "Mandir", confidence=0.95)
    engine.process_turn(s3, "Car", confidence=0.95)
    assert s3.sub_step == "confirm_booking"
    r_edit_drop = engine.process_turn(s3, "Drop location change karni hai", confidence=0.95)
    assert s3.sub_step == "ask_destination" and s3.destination is None
    assert s3.pickup == "Sai Baba Mandir" and r_edit_drop.receipt is None

    # Universal pause ("Ek minute rukna") and repeat ("Dobara batao") without losing slots
    r_pause = engine.process_turn(s3, "Ek minute rukna", confidence=0.95)
    assert s3.sub_step == "ask_destination" and s3.pickup == "Sai Baba Mandir" and r_pause.receipt is None
    r_rep = engine.process_turn(s3, "Dobara batao", confidence=0.95)
    assert s3.sub_step == "ask_destination" and s3.pickup == "Sai Baba Mandir" and r_rep.receipt is None


def test_natural_ordinal_choices_and_safety_exclusions():
    opts = ["Sai Baba Mandir", "Sharma ji ki Dukaan", "Rajiv Chowk Metro"]
    for phrase, expected in (
        ("Pehla wala", 0),
        ("Pehli wali", 0),
        ("First one", 0),
        ("Option one", 0),
        ("पहला वाला", 0),
        ("Doosra wala", 1),
        ("Dusri wali", 1),
        ("Second one", 1),
        ("Option number two", 1),
        ("दूसरा वाला", 1),
        ("Teesra wala", 2),
        ("Third option", 2),
    ):
        assert nlu.parse_numbered_choice(phrase, opts) == expected, phrase

    for non_choice in (
        "₹100",
        "100 rupaye",
        "9876543210",
        "First one?",
        "Pehle wala kitne ka tha?",
        "Ek minute",
        "One hundred",
    ):
        assert nlu.parse_numbered_choice(non_choice, opts) is None, non_choice


def test_low_conf_corrections_and_dropped_call_preference_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "phase1_drop.db"))
    db.init_db()
    db.reset_demo_data()
    sm._active_sessions.clear()
    sm._silence_timers.clear()

    s, _, _ = sm.get_or_start_session("+919810000003")
    sm.process_turn(s.session_id, "Auto book karna hai", confidence=0.95)
    sm.process_turn(s.session_id, "...", confidence=0.2, is_obscured=True)
    sm.process_turn(s.session_id, "...", confidence=0.2, is_obscured=True)
    # Low-conf / obscured vehicle correction must NOT mutate preferred_vehicle
    sm.process_turn(s.session_id, "Auto nahi car chahiye", confidence=0.35, is_obscured=True)
    assert s.preferred_vehicle == "auto"

    # Clear vehicle correction updates preference, then drop before destination
    sm.process_turn(s.session_id, "Auto nahi car chahiye", confidence=0.95)
    sm.process_turn(s.session_id, "Pehla wala", confidence=0.95)
    assert s.pickup == "Sai Baba Mandir" and s.preferred_vehicle == "car"

    sm.process_drop(s.session_id)
    s_re, _, dropped = sm.get_or_start_session("+919810000003")
    assert dropped is not None
    assert s_re.preferred_vehicle == "car"
    r_res = sm.process_turn(s_re.session_id, "Haan", confidence=0.95)
    assert s_re.state == DialogueState.RIDE_FLOW and s_re.sub_step == "ask_destination"
    assert s_re.pickup == "Sai Baba Mandir" and s_re.preferred_vehicle == "car"
    assert r_res.receipt is None
