"""Regression tests for low-confidence numbered choice recovery & input_source separation."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient

from backend import db
from backend.dialogue.engine import DialogueEngine
from backend.dialogue.models import DialogueState
from backend.main import app


def test_exact_obscured_numbered_choice_does_not_loop_identically():
    """Exact reproduction: ... [0.00] -> ... [0.00] -> 1 [obscured, 0.50] -> 1 [obscured, 0.50]."""
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session

    r1 = engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    assert "kya chahiye" in r1.reply.lower()

    r2 = engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    assert "1. Ride" in r2.reply
    assert "2. Food" in r2.reply
    assert "3. Ration card" in r2.reply

    # Obscured low-conf "1" must NOT auto-select and must NOT repeat the identical long menu
    r3 = engine.process_turn(s, "1", confidence=0.50, is_obscured=True)
    assert s.active_flow is None
    assert s.state == DialogueState.GREETING
    assert r3.reply != r2.reply
    assert "keypad" in r3.reply.lower()

    # Repeating obscured low-conf "1" must remain safely blocked
    r4 = engine.process_turn(s, "1", confidence=0.50, is_obscured=True)
    assert s.active_flow is None
    assert s.state == DialogueState.GREETING
    assert not s.booking_committed


def test_low_conf_non_obscured_service_uses_tentative_confirm_and_accept():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.2, is_obscured=True)

    r_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False, input_source="voice")
    assert "ride" in r_tent.reply.lower()
    assert "sahi hai" in r_tent.reply.lower()
    assert s.active_flow is None
    assert s.tentative_choice is not None

    r_ok = engine.process_turn(s, "Haan", confidence=0.95, input_source="voice")
    assert s.active_flow == "ride_flow"
    assert s.tentative_choice is None
    assert "pickup" in r_ok.reply.lower()
    assert not s.booking_committed


def test_low_conf_tentative_rejection_restores_original_menu():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    r_menu = engine.process_turn(s, "...", confidence=0.2, is_obscured=True)
    assert "1. Ride" in r_menu.reply

    r_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False, input_source="voice")
    assert "sahi hai" in r_tent.reply.lower()

    r_rej = engine.process_turn(s, "Nahi", confidence=0.95, input_source="voice")
    assert s.active_flow is None
    assert s.tentative_choice is None
    assert s.pending_choices == ["ride", "food", "paperwork"]
    assert "1. Ride" in r_rej.reply
    assert "2. Food" in r_rej.reply
    assert "3. Ration card" in r_rej.reply


def test_repeated_low_conf_digits_never_auto_select():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.2, is_obscured=True)

    r1 = engine.process_turn(s, "1", confidence=0.50, is_obscured=False, input_source="voice")
    assert "sahi hai" in r1.reply.lower()
    r2 = engine.process_turn(s, "1", confidence=0.50, is_obscured=False, input_source="voice")
    assert s.active_flow is None
    assert "keypad" in r2.reply.lower()


def test_keypad_and_dtmf_override_qa_faults_while_qa_source_preserves_them():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.2, is_obscured=True)

    # QA source with fault flags stays blocked
    r_qa = engine.process_turn(s, "1", confidence=0.50, is_obscured=True, input_source="qa")
    assert s.active_flow is None
    assert "keypad" in r_qa.reply.lower()

    # Explicit keypad input succeeds even if caller passed leftover low conf/obscured args
    r_kp = engine.process_turn(s, "1", confidence=0.50, is_obscured=True, input_source="keypad")
    assert s.active_flow == "ride_flow"
    assert "pickup" in r_kp.reply.lower()

    # Twilio DTMF on pickup choices also acts as intentional digital input
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    assert s.pending_slot == "pickup_choice"
    r_dtmf = engine.process_turn(s, "1", confidence=0.2, is_obscured=True, input_source="dtmf")
    assert s.pickup == "Sai Baba Mandir"
    assert s.sub_step == "ask_destination"
    assert "kahan jaana" in r_dtmf.reply.lower() or "destination" in r_dtmf.reply.lower() or "जाना" in r_dtmf.reply.lower()


def test_landmark_vehicle_provider_and_restaurant_low_conf_recovery_never_commits():
    engine = DialogueEngine()

    # 1. Pickup & Destination landmark tentative confirmation
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "Ride book karna hai", confidence=0.95)
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    r_p_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False)
    assert "sai baba mandir" in r_p_tent.reply.lower()
    assert "sahi hai" in r_p_tent.reply.lower()
    assert s.pickup is None
    engine.process_turn(s, "Haan", confidence=0.95)
    assert s.pickup == "Sai Baba Mandir"

    # Destination obscured twice -> choices, then low-conf "1" -> tentative confirm
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    assert s.pending_slot == "dest_choice"
    r_d_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False)
    assert "sahi hai" in r_d_tent.reply.lower()
    assert s.destination is None
    engine.process_turn(s, "Haan", confidence=0.95)
    assert s.destination is not None
    assert s.sub_step == "select_vehicle"

    # 2. Vehicle tentative confirmation -> moves to confirm_booking read-back, NEVER books!
    r_v_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False)
    assert "auto" in r_v_tent.reply.lower()
    assert "sahi hai" in r_v_tent.reply.lower()
    assert not s.booking_committed
    r_v_ok = engine.process_turn(s, "Haan", confidence=0.95)
    assert s.sub_step == "confirm_booking"
    assert not s.booking_committed
    assert "confirm" in r_v_ok.reply.lower() or "book" in r_v_ok.reply.lower()

    # 3. Provider comparison tentative confirmation -> read-back only, NEVER books!
    engine.process_turn(s, "Compare fares", confidence=0.95)
    assert s.sub_step == "select_vehicle" and s.provider_quotes
    r_prov_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False)
    assert "savera" in r_prov_tent.reply.lower()
    assert "sahi hai" in r_prov_tent.reply.lower()
    assert not s.booking_committed
    r_prov_ok = engine.process_turn(s, "Haan", confidence=0.95)
    assert s.sub_step == "confirm_booking"
    assert s.ride_provider == "Savera"
    assert not s.booking_committed
    assert "savera" in r_prov_ok.reply.lower()

    # 4. Restaurant tentative confirmation -> add_items, NEVER orders!
    sf = engine.start_call("+919810000003").session
    engine.process_turn(sf, "Khana order karna hai", confidence=0.95)
    engine.process_turn(sf, "Indirapuram", confidence=0.95)
    assert sf.sub_step == "list_restaurants"
    r_rest_tent = engine.process_turn(sf, "1", confidence=0.50, is_obscured=False)
    assert "sahi hai" in r_rest_tent.reply.lower()
    assert sf.restaurant is None
    assert not sf.food_ordered
    engine.process_turn(sf, "Haan", confidence=0.95)
    assert sf.restaurant is not None
    assert sf.sub_step == "add_items"
    assert not sf.food_ordered


def test_api_sim_turn_keypad_works_when_qa_faults_enabled(tmp_path):
    db_path = str(tmp_path / "api_keypad.db")
    os.environ["BOLAI_DB_PATH"] = db_path
    db.init_db()
    db.reset_demo_data()

    with TestClient(app) as client:
        start = client.post("/api/sim/start", json={"phone": "+919810000003"}).json()
        sid = start["session_id"]

        client.post("/api/sim/turn", json={"session_id": sid, "text": "...", "confidence": 0.0, "is_obscured": True, "input_source": "qa"})
        client.post("/api/sim/turn", json={"session_id": sid, "text": "...", "confidence": 0.0, "is_obscured": True, "input_source": "qa"})

        # Keypad turn succeeds even with low-conf fields in payload
        kp = client.post(
            "/api/sim/turn",
            json={"session_id": sid, "text": "1", "confidence": 0.50, "is_obscured": True, "input_source": "keypad"},
        ).json()
        assert kp["session"]["active_flow"] == "ride_flow"
