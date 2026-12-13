"""
SQLite persistence layer.
Tables: receipts, sms_messages, ration_card_drafts, callback_records, dropped_call_sessions.
Auto-creates schema on first import.
"""
from __future__ import annotations
import sqlite3
import json
from dataclasses import asdict
import os
import re
import time
from typing import Optional
from contextlib import contextmanager

DB_PATH = os.environ.get("BOLAI_DB_PATH", os.path.join(
    os.path.dirname(__file__), "../../data/bolai.db"
))


def _norm_phone(phone: str) -> str:
    cleaned = re.sub(r"[\s\-()]+", "", (phone or "").strip())
    if re.fullmatch(r"\d{10}", cleaned):
        return f"+91{cleaned}"
    if re.fullmatch(r"0\d{10}", cleaned):
        return f"+91{cleaned[1:]}"
    if re.fullmatch(r"91\d{10}", cleaned):
        return f"+{cleaned}"
    return cleaned

SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller_phone TEXT,
    caller_name TEXT,
    flow_type TEXT,
    language TEXT,
    summary TEXT,
    spoken_text TEXT,
    payload_json TEXT,
    receipt_text TEXT,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS sms_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller_phone TEXT,
    caller_name TEXT,
    language TEXT,
    body TEXT,
    receipt_id INTEGER,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS ration_card_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller_phone TEXT,
    caller_name TEXT,
    full_name TEXT,
    ration_card_number TEXT,
    address_landmark TEXT,
    mobile TEXT,
    mock_id TEXT,
    reference TEXT,
    helpline TEXT,
    status TEXT,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS callback_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller_phone TEXT,
    caller_name TEXT,
    language TEXT,
    pending_step TEXT,
    reason TEXT,
    created_at REAL,
    expires_at REAL
);

CREATE TABLE IF NOT EXISTS dropped_call_sessions (
    caller_phone TEXT PRIMARY KEY,
    caller_name TEXT,
    language TEXT,
    active_flow TEXT,
    sub_step TEXT,
    slots_json TEXT,
    booking_committed INTEGER DEFAULT 0,
    dropped_at REAL,
    expires_at REAL
);
"""


def _ensure_db_dir():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)


def init_db():
    _ensure_db_dir()
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


@contextmanager
def get_conn():
    _ensure_db_dir()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

def save_receipt(receipt: dict) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO receipts
               (caller_phone, caller_name, flow_type, language, summary,
                spoken_text, payload_json, receipt_text, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                _norm_phone(receipt.get("caller_phone", "")),
                receipt.get("caller_name"),
                receipt.get("type"),
                receipt.get("language"),
                receipt.get("summary"),
                receipt.get("spoken_text"),
                json.dumps(receipt.get("payload", {})),
                receipt.get("receipt_text"),
                time.time(),
            )
        )
        return cur.lastrowid


def get_receipts(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM receipts ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# SMS
# ---------------------------------------------------------------------------

def save_sms(caller_phone: str, caller_name: Optional[str], language: str,
             body: str, receipt_id: Optional[int] = None):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sms_messages
               (caller_phone, caller_name, language, body, receipt_id, created_at)
               VALUES (?,?,?,?,?,?)""",
            (_norm_phone(caller_phone), caller_name, language, body, receipt_id, time.time())
        )


def get_sms(caller_phone: Optional[str] = None, limit: int = 100) -> list[dict]:
    with get_conn() as conn:
        if caller_phone:
            rows = conn.execute(
                "SELECT * FROM sms_messages WHERE caller_phone=? ORDER BY created_at DESC LIMIT ?",
                (_norm_phone(caller_phone), limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sms_messages ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Ration card drafts
# ---------------------------------------------------------------------------

def save_ration_draft(draft: dict) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO ration_card_drafts
               (caller_phone, caller_name, full_name, ration_card_number,
                address_landmark, mobile, mock_id, reference, helpline, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _norm_phone(draft.get("caller_phone", "")),
                draft.get("caller_name"),
                draft.get("full_name"),
                draft.get("ration_card_number"),
                draft.get("address_landmark"),
                draft.get("mobile"),
                draft.get("mock_id"),
                draft.get("reference"),
                draft.get("helpline"),
                draft.get("status", "saved_demo"),
                time.time(),
            )
        )
        return cur.lastrowid


def get_ration_drafts(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM ration_card_drafts ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Callback records
# ---------------------------------------------------------------------------

def save_callback_record(record: dict) -> int:
    now = time.time()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO callback_records
               (caller_phone, caller_name, language, pending_step, reason, created_at, expires_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                _norm_phone(record.get("caller_phone", "")),
                record.get("caller_name"),
                record.get("language"),
                record.get("pending_step"),
                record.get("reason"),
                now,
                now + 1800,
            )
        )
        return cur.lastrowid


def get_callback_records(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM callback_records ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Dropped call sessions
# ---------------------------------------------------------------------------

def save_dropped_session(session, ttl_seconds: float = 1800.0) -> None:
    """session is a DialogueSession object."""
    now = time.time()
    slots = json.dumps({
        "pickup": session.pickup,
        "destination": session.destination,
        "ride_type": session.ride_type,
        "preferred_vehicle": getattr(session, "preferred_vehicle", None),
        "max_budget": getattr(session, "max_budget", None),
        "ride_priority": getattr(session, "ride_priority", None),
        "last_recommended_provider": getattr(session, "last_recommended_provider", ""),
        "last_recommended_type": getattr(session, "last_recommended_type", None),
        "excluded_providers": getattr(session, "excluded_providers", []),
        "ride_provider": session.ride_provider,
        "provider_quotes": [asdict(q) for q in session.provider_quotes],
        "restaurant": session.restaurant,
        "restaurant_eta": session.restaurant_eta,
        "cart": session.cart,
        "delivery_address": session.delivery_address,
        "food_ordered": session.food_ordered,
        "paper_field_index": session.paper_field_index,
        "paperwork_done": session.paperwork_done,
        "active_pack_id": getattr(session, "active_pack_id", None),
        "pack_step_index": getattr(session, "pack_step_index", 0),
        "pack_slots": getattr(session, "pack_slots", {}) or {},
        "pack_committed": getattr(session, "pack_committed", False),
    })
    with get_conn() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO dropped_call_sessions
               (caller_phone, caller_name, language, active_flow, sub_step,
                slots_json, booking_committed, dropped_at, expires_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                _norm_phone(session.caller_phone),
                session.caller_name,
                session.language,
                session.active_flow,
                session.sub_step,
                slots,
                1 if session.booking_committed else 0,
                now,
                now + ttl_seconds,
            )
        )


def get_dropped_session(caller_phone: str) -> Optional[dict]:
    now = time.time()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM dropped_call_sessions WHERE caller_phone=? AND expires_at > ?",
            (_norm_phone(caller_phone), now)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        slots = json.loads(d.get("slots_json", "{}"))
        d.update(slots)
        d["booking_committed"] = bool(d.get("booking_committed", 0))
        return d


def clear_dropped_session(caller_phone: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM dropped_call_sessions WHERE caller_phone=?", (_norm_phone(caller_phone),))


# ---------------------------------------------------------------------------
# Dashboard helpers
# ---------------------------------------------------------------------------

def get_dashboard_data() -> dict:
    return {
        "receipts": get_receipts(50),
        "sms_by_caller": _sms_by_caller(),
        "ration_drafts": get_ration_drafts(50),
        "callbacks": get_callback_records(50),
    }


def _sms_by_caller() -> dict:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM sms_messages ORDER BY created_at ASC"
        ).fetchall()
        result = {}
        for row in rows:
            phone = row["caller_phone"]
            if phone not in result:
                result[phone] = {
                    "caller_name": row["caller_name"],
                    "language": row["language"],
                    "messages": [],
                }
            result[phone]["messages"].append({
                "body": row["body"],
                "created_at": row["created_at"],
            })
        return result


def reset_demo_data():
    """Clear all demo tables for a fresh demo."""
    with get_conn() as conn:
        conn.executescript("""
            DELETE FROM receipts;
            DELETE FROM sms_messages;
            DELETE FROM ration_card_drafts;
            DELETE FROM callback_records;
            DELETE FROM dropped_call_sessions;
        """)
