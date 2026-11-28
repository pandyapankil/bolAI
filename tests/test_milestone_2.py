"""
Milestone 2 dedicated test suite:
- Repeat caller vs new caller greeting
- SQLite persistence roundtrips
- 30-min drop expiry (live AND actually expired)
- Completed calls not persisted as dropped-call resumes
- Double silence callback creation
"""
from __future__ import annotations
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.dialogue.engine import DialogueEngine
from backend import db
from backend import session_manager as sm

RAMESH_PHONE = "+919810000001"
LAKSHMI_PHONE = "+919810000002"
NEW_CALLER_PHONE = "+919810099999"


def test_repeat_caller_vs_new_caller():
    engine = DialogueEngine()

    res_ramesh = engine.start_call(RAMESH_PHONE)
    assert "Ramesh" in res_ramesh.reply
    assert "Namaste!" in res_ramesh.reply and "வணக்கம்" not in res_ramesh.reply

    res_lakshmi = engine.start_call(LAKSHMI_PHONE)
    assert "Lakshmi" in res_lakshmi.reply
    assert "வணக்கம்!" in res_lakshmi.reply and "Namaste" not in res_lakshmi.reply

    res_new = engine.start_call(NEW_CALLER_PHONE)
    assert "naam" in res_new.reply.lower() or "பெயர்" in res_new.reply
    assert res_new.session.caller_name is None

    engine.process_turn(res_new.session, "Sunita")
    assert res_new.session.caller_name == "Sunita"
    assert res_new.session.sub_step == "ask_service"


def test_sqlite_persistence_roundtrip():
    db.init_db()
    db.reset_demo_data()

    rec = {
        "caller_phone": "+919810000001",
        "caller_name": "Ramesh",
        "type": "ride",
        "language": "hi",
        "summary": "Ride: Mandir -> Station",
        "spoken_text": "Booking ho gayi",
        "payload": {"fare": 80, "eta": 6},
        "receipt_text": "[SMS Receipt]\nFare: ₹80",
    }
    rid = db.save_receipt(rec)
    assert rid > 0

    db.save_sms("+919810000001", "Ramesh", "hi", "[SMS Receipt]\nFare: ₹80", rid)
    sms_list = db.get_sms("+919810000001")
    assert len(sms_list) == 1
    assert sms_list[0]["body"] == "[SMS Receipt]\nFare: ₹80"

    draft_id = db.save_ration_draft({
        "caller_phone": "+919810000001",
        "caller_name": "Ramesh",
        "full_name": "Ram Kumar Sharma",
        "ration_card_number": "44556677",
        "address_landmark": "near Sai Baba Mandir",
        "mobile": "9876543210",
        "mock_id": "MOCK-ID-1234",
        "reference": "RC-2024-1251",
        "helpline": "1800000000",
        "status": "saved_demo",
    })
    assert draft_id > 0
    drafts = db.get_ration_drafts()
    assert len(drafts) == 1
    assert drafts[0]["reference"] == "RC-2024-1251"

    cb_id = db.save_callback_record({
        "caller_phone": "+919810000001",
        "caller_name": "Ramesh",
        "language": "hi",
        "pending_step": "ride_flow:confirm_booking",
        "reason": "double_silence_timeout",
    })
    assert cb_id > 0
    cbs = db.get_callback_records()
    assert len(cbs) == 1
    assert cbs[0]["pending_step"] == "ride_flow:confirm_booking"
    assert cbs[0]["expires_at"] > time.time()


def test_dropped_session_30_min_expiry():
    db.init_db()
    db.reset_demo_data()

    engine = DialogueEngine()
    session = engine.start_call(RAMESH_PHONE).session
    session.active_flow = "ride_flow"
    session.sub_step = "confirm_booking"
    session.pickup = "Sai Baba Mandir"
    session.destination = "Railway Station"
    session.ride_type = "auto"

    # Active within 30 minutes
    db.save_dropped_session(session, ttl_seconds=1800)
    retrieved = db.get_dropped_session(RAMESH_PHONE)
    assert retrieved is not None
    assert retrieved["pickup"] == "Sai Baba Mandir"

    # Expired (>30 minutes) -> must NOT be returned
    db.save_dropped_session(session, ttl_seconds=-5)
    assert db.get_dropped_session(RAMESH_PHONE) is None


def test_completed_call_drop_not_resumed():
    db.init_db()
    db.reset_demo_data()
    session, _, _ = sm.get_or_start_session(RAMESH_PHONE)
    sm.process_turn(session.session_id, "Auto book karna hai")
    sm.process_turn(session.session_id, "Mandir")
    sm.process_turn(session.session_id, "Railway Station")
    sm.process_turn(session.session_id, "Auto")
    sm.process_turn(session.session_id, "Haan")
    sm.process_drop(session.session_id)
    assert db.get_dropped_session(RAMESH_PHONE) is None


def test_double_silence_callback_creation():
    engine = DialogueEngine()
    session = engine.start_call(RAMESH_PHONE).session
    session.active_flow = "ride_flow"
    session.sub_step = "ask_destination"

    t1 = engine.process_silence_timeout(session)
    assert t1.call_ended is False
    assert t1.callback_record is None
    assert session.silence_timeout_count == 1

    t2 = engine.process_silence_timeout(session)
    assert t2.call_ended is True
    assert t2.callback_record is not None
    assert t2.callback_record["caller_phone"] == RAMESH_PHONE
    assert t2.callback_record["pending_step"] == "ride_flow:ask_destination"
    assert t2.callback_record["reason"] == "double_silence_timeout"
