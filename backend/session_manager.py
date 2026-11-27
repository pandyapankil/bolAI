"""
Session manager: holds active in-memory sessions, dispatches turns,
and manages the 5-second silence timer.
"""
from __future__ import annotations
import asyncio
import time
from typing import Optional
from .dialogue.engine import DialogueEngine, TurnResult
from .dialogue.models import DialogueSession
from . import db

_engine = DialogueEngine()
_active_sessions: dict[str, DialogueSession] = {}  # session_id → session
_silence_tasks: dict[str, asyncio.Task] = {}       # session_id → timer task


def get_or_start_session(caller_phone: str) -> tuple[DialogueSession, str, Optional[dict]]:
    """
    Start a new call. Returns (session, opening_reply, dropped_record_or_none).
    Checks for a live dropped session first.
    """
    dropped = db.get_dropped_session(caller_phone)
    result = _engine.start_call(caller_phone, dropped_session=dropped)
    session = result.session
    _active_sessions[session.session_id] = session
    if dropped:
        db.clear_dropped_session(caller_phone)
    return session, result.reply, dropped


def process_turn(session_id: str, text: str,
                 confidence: Optional[float] = None,
                 is_obscured: bool = False) -> Optional[TurnResult]:
    session = _active_sessions.get(session_id)
    if not session:
        return None
    result = _engine.process_turn(session, text, confidence=confidence, is_obscured=is_obscured)
    _persist_result(result)
    if result.call_ended:
        _end_session(session_id)
    return result


def process_silence(session_id: str) -> Optional[TurnResult]:
    session = _active_sessions.get(session_id)
    if not session:
        return None
    result = _engine.process_silence_timeout(session)
    if result.callback_record:
        db.save_callback_record(result.callback_record)
    if result.call_ended:
        db.save_dropped_session(session)
        _end_session(session_id)
    return result


def process_drop(session_id: str) -> Optional[TurnResult]:
    session = _active_sessions.get(session_id)
    if not session:
        return None
    result = _engine.process_drop(session)
    db.save_dropped_session(session)
    _end_session(session_id)
    return result


def process_interrupt(session_id: str) -> Optional[TurnResult]:
    session = _active_sessions.get(session_id)
    if not session:
        return None
    return _engine.process_interrupt(session)


def get_session(session_id: str) -> Optional[DialogueSession]:
    return _active_sessions.get(session_id)


def get_all_sessions() -> list[dict]:
    return [s.to_dict() for s in _active_sessions.values()]


def _persist_result(result: TurnResult):
    if result.receipt:
        rid = db.save_receipt(result.receipt)
        if result.sms:
            db.save_sms(
                result.session.caller_phone,
                result.session.caller_name,
                result.session.language,
                result.sms,
                rid,
            )
    if result.ration_draft:
        db.save_ration_draft(result.ration_draft)
    if result.callback_record:
        db.save_callback_record(result.callback_record)


def _end_session(session_id: str):
    _active_sessions.pop(session_id, None)
    task = _silence_tasks.pop(session_id, None)
    if task and not task.done():
        task.cancel()
