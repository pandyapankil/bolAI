"""
Session manager: holds active in-memory sessions, dispatches turns,
and manages the 5-second silence timer.
"""
from __future__ import annotations
import asyncio
from typing import Optional, Callable, Awaitable
from .dialogue.engine import DialogueEngine, TurnResult
from .dialogue.models import DialogueSession
from .runtime.audio_hygiene import SilenceTimer
from .runtime.fulfillment import get_fulfillment_adapter
from . import db

_engine = DialogueEngine()
_active_sessions: dict[str, DialogueSession] = {}     # session_id -> session
_silence_timers: dict[str, SilenceTimer] = {}        # session_id -> SilenceTimer


def _is_anonymous_phone(phone: Optional[str]) -> bool:
    clean = (phone or "").strip().lower()
    return not clean or clean in {"unknown", "anonymous", "private", "restricted", "withheld"}


def get_or_start_session(
    caller_phone: str,
    caller_name: Optional[str] = None,
) -> tuple[DialogueSession, str, Optional[dict]]:
    """
    Start a new call. Returns (session, opening_reply, dropped_record_or_none).
    Checks for a live dropped session only when caller identity is non-anonymous.
    """
    is_anon = _is_anonymous_phone(caller_phone)
    dropped = None if is_anon else db.get_dropped_session(caller_phone)
    result = _engine.start_call(
        caller_phone,
        dropped_session=dropped,
        caller_name=caller_name,
    )
    session = result.session
    _active_sessions[session.session_id] = session
    if dropped and not is_anon:
        db.clear_dropped_session(caller_phone)
    return session, result.reply, dropped


def start_silence_timer(
    session_id: str,
    on_timeout: Callable[[TurnResult], Awaitable[None]],
    timeout_seconds: float = 5.0,
) -> None:
    """Start or reset the 5-second server-side silence timer for an active call."""
    cancel_silence_timer(session_id)
    if session_id not in _active_sessions:
        return

    async def _handle():
        res = process_silence(session_id)
        if res is not None:
            await on_timeout(res)

    timer = SilenceTimer(timeout_seconds=timeout_seconds, on_timeout=_handle)
    _silence_timers[session_id] = timer
    timer.start()


def cancel_silence_timer(session_id: str) -> None:
    timer = _silence_timers.pop(session_id, None)
    if timer:
        timer.cancel()


def process_turn(session_id: str, text: str,
                 confidence: Optional[float] = None,
                 is_obscured: bool = False,
                 input_source: str = "voice") -> Optional[TurnResult]:
    session = _active_sessions.get(session_id)
    if not session:
        return None
    cancel_silence_timer(session_id)
    result = _engine.process_turn(
        session,
        text,
        confidence=confidence,
        is_obscured=is_obscured,
        input_source=input_source,
    )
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
        if not session.is_task_finished() and not _is_anonymous_phone(session.caller_phone):
            db.save_dropped_session(session)
        _end_session(session_id)
    return result


def process_drop(session_id: str) -> Optional[TurnResult]:
    session = _active_sessions.get(session_id)
    if not session:
        return None
    result = _engine.process_drop(session)
    if not session.is_task_finished() and not _is_anonymous_phone(session.caller_phone):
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
        dispatch_info = get_fulfillment_adapter().dispatch(result.receipt)
        result.receipt["fulfillment"] = dispatch_info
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
    cancel_silence_timer(session_id)
