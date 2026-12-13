"""Regression tests reproducing P0.1-P0.4 and P1.1-P1.2 defects."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient

from backend import db, session_manager as sm
from backend.dialogue.engine import DialogueEngine
from backend.dialogue.models import DialogueState
from backend.main import app


def test_p01_recommendation_acceptance_loop_and_two_step_consent():
    """P0.1: Recommendation -> Haan -> read-back (0 receipts) -> Haan -> 1 receipt."""
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session

    engine.process_turn(s, "Mandir se Railway Station jaana hai", confidence=0.95)
    engine.process_turn(s, "Mere paas sirf sau rupaye hain", confidence=0.95)
    r_rec = engine.process_turn(s, "Lekin mujhe jaldi jaana hai", confidence=0.95)
    assert "raahi" in r_rec.reply.lower()
    assert s.sub_step == "select_vehicle"
    assert not s.booking_committed

    # Haan accepts the recommendation -> moves to confirm_booking read-back, 0 receipts
    r_accept = engine.process_turn(s, "Haan", confidence=0.95)
    assert s.sub_step == "confirm_booking"
    assert s.ride_provider == "Raahi"
    assert s.ride_type == "auto"
    assert not s.booking_committed
    assert r_accept.receipt is None
    assert "raahi" in r_accept.reply.lower() and "95" in r_accept.reply

    # Second explicit Haan commits exactly once
    r_book = engine.process_turn(s, "Haan", confidence=0.95)
    assert s.booking_committed
    assert r_book.receipt is not None

    # Repeated approval does not create duplicate receipt
    r_dup = engine.process_turn(s, "Haan", confidence=0.95)
    assert r_dup.receipt is None


def test_p01_wait_does_not_accept_recommendation():
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "Mandir se Railway Station jaana hai", confidence=0.95)
    engine.process_turn(s, "Mere paas sirf sau rupaye hain", confidence=0.95)
    engine.process_turn(s, "Lekin mujhe jaldi jaana hai", confidence=0.95)

    r_wait = engine.process_turn(s, "Haan, ruko", confidence=0.95)
    assert s.sub_step == "select_vehicle"
    assert s.ride_provider == ""
    assert not s.booking_committed
    assert r_wait.receipt is None


def test_p02_p03_budget_filters_eligible_options_and_blocks_overbudget_selection():
    """P0.2 & P0.3: Budget 100 exposes only Savera & Raahi; choice 3 and Safar are blocked; Budget 50 is empty."""
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session

    engine.process_turn(s, "Mandir se Railway Station jaana hai", confidence=0.95)
    r_b100 = engine.process_turn(s, "Mere paas sirf sau rupaye hain", confidence=0.95)
    assert "savera" in r_b100.reply.lower() and "raahi" in r_b100.reply.lower()
    assert "safar" not in r_b100.reply.lower()

    # API/dashboard ride_options must match spoken menu (2 options only)
    eligible_fares = [q["fare"] for q in s.to_dict()["ride_options"]]
    assert eligible_fares == [80, 95]

    # Choosing "3" must NOT select Safar ₹210
    r_c3 = engine.process_turn(s, "3", confidence=1.0, input_source="keypad")
    assert s.sub_step == "select_vehicle"
    assert s.ride_provider == ""
    assert not s.booking_committed
    assert "safar" not in r_c3.reply.lower()

    # Asking for unaffordable car triggers budget conflict, NOT booking approval
    r_car = engine.process_turn(s, "Car chahiye", confidence=0.95)
    assert s.sub_step == "select_vehicle"
    assert "210" in r_car.reply and "100" in r_car.reply
    assert not s.booking_committed

    # Budget 50 -> zero eligible providers; "1" must NOT select Savera ₹80
    r_b50 = engine.process_turn(s, "Budget 50 hai", confidence=0.95)
    assert s.to_dict()["ride_options"] == []
    r_one = engine.process_turn(s, "1", confidence=1.0, input_source="keypad")
    assert s.ride_provider == ""
    assert s.sub_step == "select_vehicle"
    assert not s.booking_committed
    assert "50" in r_b50.reply and "50" in r_one.reply


def test_p04_negated_provider_never_selects_rejected_provider():
    """P0.4: 'Raahi nahi chahiye', 'Raahi nahi car chahiye', 'Raahi nahi, Savera chahiye', 'Raahi mat book karo'."""
    engine = DialogueEngine()

    # 1. Raahi nahi chahiye -> must NOT select Raahi
    s1 = engine.start_call("+919810000003").session
    engine.process_turn(s1, "Mandir se Railway Station jaana hai", confidence=0.95)
    engine.process_turn(s1, "Compare fares", confidence=0.95)
    r1 = engine.process_turn(s1, "Raahi nahi chahiye", confidence=0.95)
    assert s1.ride_provider != "Raahi"
    assert s1.sub_step == "select_vehicle"
    assert "savera" in r1.reply.lower()

    # 2. Raahi nahi car chahiye -> selects or offers Car, NOT Raahi
    s2 = engine.start_call("+919810000003").session
    engine.process_turn(s2, "Mandir se Railway Station jaana hai", confidence=0.95)
    engine.process_turn(s2, "Compare fares", confidence=0.95)
    engine.process_turn(s2, "Raahi nahi car chahiye", confidence=0.95)
    assert s2.ride_provider != "Raahi"
    assert s2.preferred_vehicle == "car"

    # 3. Raahi nahi, Savera chahiye -> selects Savera for read-back
    s3 = engine.start_call("+919810000003").session
    engine.process_turn(s3, "Mandir se Railway Station jaana hai", confidence=0.95)
    engine.process_turn(s3, "Compare fares", confidence=0.95)
    engine.process_turn(s3, "Raahi nahi, Savera chahiye", confidence=0.95)
    assert s3.ride_provider == "Savera"
    assert s3.sub_step == "confirm_booking"
    assert not s3.booking_committed

    # 4. Raahi mat book karo -> never selects Raahi
    s4 = engine.start_call("+919810000003").session
    engine.process_turn(s4, "Mandir se Railway Station jaana hai", confidence=0.95)
    engine.process_turn(s4, "Compare fares", confidence=0.95)
    engine.process_turn(s4, "Raahi mat book karo", confidence=0.95)
    assert s4.ride_provider != "Raahi"
    assert not s4.booking_committed


def test_p11_mixed_obscured_then_non_obscured_low_conf_recovery():
    """P1.1: ... [0.00] -> ... [0.00] -> 1 [obscured, 0.50] -> 1 [NOT obscured, 0.50] -> Haan."""
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session

    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    r_menu = engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    assert "1. Ride" in r_menu.reply

    # Obscured digit -> keypad recovery
    r_obs = engine.process_turn(s, "1", confidence=0.50, is_obscured=True)
    assert "keypad" in r_obs.reply.lower()
    assert s.active_flow is None

    # Next turn: recognizable non-obscured low-conf digit -> targeted tentative confirmation!
    r_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False)
    assert "ride" in r_tent.reply.lower()
    assert "sahi hai" in r_tent.reply.lower()
    assert s.tentative_choice is not None

    # Clear Haan -> advances to pickup ONLY (not helpline, not booking)
    r_haan = engine.process_turn(s, "Haan", confidence=0.95)
    assert s.active_flow == "ride_flow"
    assert "pickup" in r_haan.reply.lower()
    assert "1 8 0 0" not in r_haan.reply


def test_p12_keypad_source_rejects_arbitrary_affirmative_text(tmp_path):
    """P1.2: input_source='keypad' must NOT normalize arbitrary affirmative text like 'Haan, book kar do'."""
    db_path = str(tmp_path / "p12_contract.db")
    os.environ["BOLAI_DB_PATH"] = db_path
    db.init_db()
    db.reset_demo_data()

    with TestClient(app) as client:
        start = client.post("/api/sim/start", json={"phone": "+919810000003"}).json()
        sid = start["session_id"]
        client.post("/api/sim/turn", json={"session_id": sid, "text": "Mandir se Metro jaana hai", "confidence": 0.95})
        client.post("/api/sim/turn", json={"session_id": sid, "text": "Auto", "confidence": 0.95})

        # Arbitrary text tagged input_source='keypad' with low confidence/obscured must NOT bypass 0.7 guard!
        r_bad = client.post(
            "/api/sim/turn",
            json={
                "session_id": sid,
                "text": "Haan, book kar do",
                "confidence": 0.40,
                "is_obscured": True,
                "input_source": "keypad",
            },
        ).json()
        assert r_bad["session"]["booking_committed"] is False
        assert r_bad["receipt"] is None


def test_p03_budget_matrix_and_drop_redial_eligibility(tmp_path, monkeypatch):
    """P0.3 & Verification #8: Test budgets 50/80/95/100/210 and drop/redial eligibility."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "p03_matrix.db"))
    db.init_db()
    db.reset_demo_data()
    sm._active_sessions.clear()
    sm._silence_timers.clear()

    s, _, _ = sm.get_or_start_session("+919810000003")
    sm.process_turn(s.session_id, "Mandir se Railway Station jaana hai", confidence=0.95)
    sm.process_turn(s.session_id, "Compare fares", confidence=0.95)

    for budget, expected_fares in [
        (50, []),
        (80, [80]),
        (95, [80, 95]),
        (100, [80, 95]),
        (210, [80, 95, 210]),
    ]:
        sm.process_turn(s.session_id, f"Budget {budget} hai", confidence=0.95)
        assert [q["fare"] for q in s.to_dict()["ride_options"]] == expected_fares

    # Set ₹100 budget + exclude Raahi, then drop & redial -> eligibility preserved!
    sm.process_turn(s.session_id, "Budget 100 hai", confidence=0.95)
    sm.process_turn(s.session_id, "Raahi nahi chahiye", confidence=0.95)
    assert [q["fare"] for q in s.to_dict()["ride_options"]] == [80]
    sm.process_drop(s.session_id)

    s_re, _, is_redial = sm.get_or_start_session("+919810000003")
    assert is_redial
    sm.process_turn(s_re.session_id, "Haan", confidence=0.95)
    assert s_re.max_budget == 100
    assert "Raahi" in s_re.excluded_providers
    assert [q["fare"] for q in s_re.to_dict()["ride_options"]] == [80]


def test_p11_out_of_turn_correction_during_tentative_choice_not_swallowed():
    """P1.1: Out-of-turn utterance during tentative choice confirmation is processed, not swallowed."""
    engine = DialogueEngine()
    s = engine.start_call("+919810000003").session
    engine.process_turn(s, "Ride book karna hai", confidence=0.95)
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    engine.process_turn(s, "...", confidence=0.0, is_obscured=True)
    r_tent = engine.process_turn(s, "1", confidence=0.50, is_obscured=False)
    assert "sahi hai" in r_tent.reply.lower()

    # Instead of Haan/Nahi, caller gives an out-of-turn vehicle correction
    r_corr = engine.process_turn(s, "Auto nahi car chahiye", confidence=0.95)
    assert s.tentative_choice is None
    assert s.preferred_vehicle == "car"
    assert "car" in r_corr.reply.lower()
